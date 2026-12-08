"""Suscettibilità senza IFFI contro S: metriche, divisione a blocchi, anteprima (#815)."""

from __future__ import annotations

import json
import random
from collections.abc import Callable, Sequence

import pytest

from limen.core import susceptibility_validation as sv
from limen.core.susceptibility_preview import model_key, percentile, preview


def test_spearman_monotono_e_inverso() -> None:
    assert sv.spearman([1, 2, 3, 4], [10, 20, 30, 400]) == pytest.approx(1.0)
    assert sv.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)


def test_spearman_senza_varianza_o_troppo_corto() -> None:
    assert sv.spearman([1, 1, 1], [1, 2, 3]) is None
    assert sv.spearman([1, 2], [1, 2]) is None
    with pytest.raises(ValueError):
        sv.spearman([1, 2, 3], [1, 2])


def test_spearman_pari_merito_con_ranghi_medi() -> None:
    # Ranghi di a: 1.5, 1.5, 3, 4: con b crescente la correlazione resta alta ma < 1.
    r = sv.spearman([1, 1, 2, 3], [1, 2, 3, 4])
    assert r is not None
    assert 0.9 < r < 1.0


def test_classi_per_quantili_e_pari_merito_insieme() -> None:
    assert sv.quantile_classes([float(i) for i in range(10)], 5) == [0, 0, 1, 1, 2, 2, 3, 3, 4, 4]
    classi = sv.quantile_classes([0.0, 0.0, 0.0, 0.0, 1.0], 5)
    assert len(set(classi[:4])) == 1
    with pytest.raises(ValueError):
        sv.quantile_classes([1.0], 1)


def test_accordo_fra_classi() -> None:
    a = [float(i) for i in range(100)]
    uguale = sv.class_agreement(a, [x * 3 + 1 for x in a])
    assert uguale.exact == 1.0
    assert uguale.within_one == 1.0
    assert uguale.kappa == pytest.approx(1.0)
    rovescio = sv.class_agreement(a, [-x for x in a])
    assert rovescio.exact == pytest.approx(0.2)  # solo la classe di mezzo coincide
    assert rovescio.kappa is not None and rovescio.kappa <= 0
    assert sv.class_agreement([], []).kappa is None


def test_roc_dagli_estremi() -> None:
    perfetta = sv.roc_points([0.9, 0.8, 0.7], [0.1, 0.2, 0.3], points=5)
    assert perfetta[0] == (0.0, 0.0)
    assert perfetta[-1] == (1.0, 1.0)
    assert (0.0, 1.0) in perfetta
    xs = [x for x, _ in perfetta]
    assert xs == sorted(xs)
    assert sv.roc_points([], [0.1]) == []


def _righe(n: int = 40, seed: int = 1) -> list[sv.CellRow]:
    """Una griglia di 40 x 40 celle da 1 km: le frane stanno sui versanti ripidi.

    S di produzione = pendenza con rumore, densità IFFI = rumore puro.
    """
    rng = random.Random(seed)
    out: list[sv.CellRow] = []
    for i in range(n):
        for j in range(n):
            slope = rng.uniform(0, 45)
            label = rng.random() < (0.02 + 0.5 * (slope / 45) ** 2)
            out.append(
                sv.CellRow(
                    cell_id=f"c{i}-{j}",
                    x=i * 1000.0 + 500,
                    y=j * 1000.0 + 500,
                    factors=sv.CellFactors(
                        slope_deg=slope,
                        lithology="argille" if (i + j) % 2 else "calcari",
                        landuse_code=None,
                        twi=None,
                    ),
                    s_static=slope / 45 + rng.uniform(-0.3, 0.3),
                    iffi_density=rng.random(),
                    label=label,
                )
            )
    return out


@pytest.fixture(scope="module")
def validazione() -> tuple[list[sv.CellRow], sv.Validation]:
    rows = _righe()
    return rows, sv.validate(rows, sv.ValidationProtocol(block_m=5000.0, resamples=200))


def test_il_modello_senza_iffi_distingue_e_la_densita_a_caso_no(
    validazione: tuple[list[sv.CellRow], sv.Validation],
) -> None:
    _, v = validazione
    model = v.auc[sv.MODEL].auc
    caso = v.auc[sv.IFFI_ONLY].auc
    assert model is not None and model > 0.7
    assert caso is not None and abs(caso - 0.5) < 0.1
    diff = v.difference[sv.IFFI_ONLY]
    assert diff.low is not None and diff.low > 0
    assert v.coverage["slope"] == 1.0
    assert v.coverage["twi"] == 0.0
    assert v.blocks == 64  # 40 km / 5 km per lato
    corr = v.rank_correlation[sv.PRODUCTION]
    assert corr is not None and corr > 0.5
    assert v.agreement.cells == len(validazione[0])


def test_divisione_a_blocchi_nessuna_cella_vicina_in_addestramento() -> None:
    """Ogni cella è tenuta fuori una volta sola, a blocchi interi, mai in addestramento
    accanto a un blocco di prova: è il margine che toglie la memoria della mappa."""
    from limen_core.susceptibility import block_of, spatial_cv

    rows = _righe(20)
    visti: list[list[sv.CellRow]] = []

    def fit(train: Sequence[sv.CellRow]) -> Callable[[sv.CellRow], float | None]:
        visti.append(list(train))
        return lambda r: r.s_static

    cv = spatial_cv(
        rows,
        position=lambda r: (r.x, r.y),
        label=lambda r: r.label,
        fit=fit,
        block_m=5000.0,
        folds=4,
        buffer_blocks=1,
    )
    assert sorted(h.index for h in cv.held_out) == list(range(len(rows)))
    blocco_piega: dict[tuple[int, int], int] = {}
    for h in cv.held_out:
        assert blocco_piega.setdefault(h.block, h.fold) == h.fold
    for k, train in enumerate(visti):
        prova = {b for b, f in blocco_piega.items() if f == k}
        for r in train:
            bx, by = block_of(r.x, r.y, 5000.0)
            assert all(abs(bx - px) > 1 or abs(by - py) > 1 for px, py in prova)


def test_validazione_impossibile_senza_frane() -> None:
    rows = [
        sv.CellRow(
            "c", float(i * 1000), 0.0, sv.CellFactors(10.0, None, None, None), 0.1, 0.0, False
        )
        for i in range(30)
    ]
    with pytest.raises(ValueError):
        sv.validate(rows, sv.ValidationProtocol(block_m=5000.0, folds=2, resamples=10))


def test_metriche_e_report(validazione: tuple[list[sv.CellRow], sv.Validation]) -> None:
    _, v = validazione
    m = sv.metrics(v, aoi_id="it-test", truth="iffi")
    json.dumps(m)  # serializzabile così com'è
    assert set(m["auc"]) == {sv.MODEL, sv.PRODUCTION, sv.IFFI_ONLY}
    assert m["protocol"]["block_m"] == 5000.0
    assert m["class_agreement"]["classes"] == 5
    testo = sv.markdown(v, aoi_id="it-test", truth="iffi")
    assert "circolare" in testo
    assert "niente di questo report entra nel punteggio" in testo
    assert "indipendente" in sv.markdown(v, aoi_id="it-test", truth="events")


def test_anteprima_dal_modello_salvato(validazione: tuple[list[sv.CellRow], sv.Validation]) -> None:
    rows, v = validazione
    model = json.loads(
        json.dumps(
            sv.preview_model(rows, v, aoi_id="it-test", truth="iffi", fitted_at="2026-12-08")
        )
    )
    assert len(model["score_quantiles"]) == sv.QUANTILES
    ripida = preview(model, sv.CellFactors(40.0, "argille", None, None), s_static=0.9)
    piana = preview(model, sv.CellFactors(1.0, "argille", None, None), s_static=0.1)
    assert ripida.score is not None and piana.score is not None
    assert ripida.score > piana.score
    assert ripida.percentile is not None and piana.percentile is not None
    assert ripida.percentile > piana.percentile
    assert ripida.unknown == ["land_cover", "twi"]
    assert ripida.contributions["twi"] is None
    assert ripida.s_percentile is not None and ripida.s_percentile > 50
    ignota = preview(model, sv.CellFactors(None, None, None, None), s_static=None)
    assert ignota.score is None and ignota.percentile is None and ignota.s_percentile is None
    assert model_key("it-test") == "susceptibility/experimental/it-test.json"


def test_percentile() -> None:
    q = [0.0, 1.0, 2.0, 3.0]
    assert percentile(q, -1.0) == 0.0
    assert percentile(q, 3.0) == 100.0
    assert percentile([], 1.0) is None
    assert percentile(q, float("nan")) is None
