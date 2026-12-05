"""Il truth set del backtest frane, filtrato per precisione e sorgente."""

from __future__ import annotations

import pytest

from limen.cli.backtest import PRECISIONI_LUOGO, descrivi_verita, precisioni_fino_a


@pytest.mark.parametrize(
    ("massima", "attese"),
    [("P0", ["P0"]), ("P1", ["P0", "P1"]), ("P10", ["P0", "P1", "P10"])],
)
def test_una_precisione_tiene_anche_quelle_piu_strette(massima: str, attese: list[str]) -> None:
    assert precisioni_fino_a(massima) == attese


def test_la_piu_larga_tiene_tutta_la_scala() -> None:
    assert precisioni_fino_a("P100") == list(PRECISIONI_LUOGO)


def test_il_report_dice_che_verita_ha_usato() -> None:
    assert descrivi_verita(None, None) == "ogni precisione; ogni sorgente"
    assert descrivi_verita(["P0", "P1"], ["stampa"]) == "precisione P1 o migliore; sorgenti stampa"


def test_senza_far_max_il_far_e_informazione_e_decide_la_discriminazione() -> None:
    from limen.cli.backtest import _righe_gate_far_e_discriminazione

    righe = _righe_gate_far_e_discriminazione(
        far=0.95, far_max=None, quota_allertate=0.05, discriminazione=2.7, discriminazione_min=2.0
    )
    assert "non è un gate" in righe[0]
    assert righe[1].endswith("**PASS**")
    fallita = _righe_gate_far_e_discriminazione(
        far=0.95, far_max=0.30, quota_allertate=0.53, discriminazione=1.2, discriminazione_min=2.0
    )
    assert fallita[0].endswith("**FAIL**")
    assert fallita[1].endswith("**FAIL**")


def test_a_parita_di_carico_si_accende_la_quota_chiesta_e_non_la_classe() -> None:
    from datetime import UTC, datetime, timedelta

    from limen.cli.backtest import colte_a_carico

    t0 = datetime(2019, 11, 1, tzinfo=UTC)
    frana = t0 + timedelta(hours=10)
    truth = {"a": frana, "b": frana}
    verita = {"a": [(t0, 0.6)], "b": [(t0, 0.2)]}
    massimi = [0.6, 0.2] + [0.1] * 8 + [0.0] * 10

    soglia, effettivo, colte = colte_a_carico(
        massimi, verita, truth, carico=0.05, lead_max_hours=72
    )
    assert (soglia, effettivo, colte) == (0.6, 0.05, 1)
    _, effettivo, colte = colte_a_carico(massimi, verita, truth, carico=0.10, lead_max_hours=72)
    assert (effettivo, colte) == (0.10, 2)
    # Le celle a zero non si accendono: chiedere il 90 % ne accende il 50 %.
    soglia, effettivo, _ = colte_a_carico(massimi, verita, truth, carico=0.9, lead_max_hours=72)
    assert (soglia, effettivo) == (0.1, 0.5)


def test_per_comune_conta_comuni_giorno_e_la_finestra_di_72_ore() -> None:
    from datetime import UTC, datetime, timedelta

    from limen.cli.backtest import per_comune

    # Quattro giorni orari; il giorno si legge in ora italiana.
    ore = [datetime(2019, 11, 1, tzinfo=UTC) + timedelta(hours=h) for h in range(96)]
    frana = ore[90]
    orario = {
        # Moderato solo 100 ore prima: fuori dalla finestra di 72.
        "fuori": [0.5 if h == 0 else 0.0 for h in range(96)],
        # Moderato 20 ore prima.
        "dentro": [0.4 if h == 70 else 0.0 for h in range(96)],
        **{f"calmo{k}": [0.1] * 96 for k in range(8)},
    }
    verita = {"fuori": ore[95] + timedelta(hours=10), "dentro": frana}
    c = per_comune(orario, ore, verita, soglia_classe=0.35, finestra_ore=72, carico=0.10)
    assert (c.eventi, c.colti_classe) == (2, 1)
    # Due comuni-giorno ≥ Moderato su dieci comuni per cinque giorni italiani
    # (le 96 ore UTC toccano il 1°-5 novembre a Roma).
    assert c.carico_classe == pytest.approx(2 / 50)
    # Il 10 % sono cinque comuni-giorno: i calmi a 0,1 sono quaranta pari
    # merito e accenderli tutti supererebbe il carico, quindi la soglia sale a
    # 0,4. «fuori» resta mancato: è sopra soglia solo prima della finestra.
    assert c.soglia_carico == 0.4
    assert c.carico_effettivo == pytest.approx(2 / 50)
    assert c.colti_carico == 1
    # Un comune senza celle nel backtest non è un evento colto.
    vuoto = per_comune({}, ore, {"x": frana}, soglia_classe=0.35, finestra_ore=72, carico=0.1)
    assert (vuoto.eventi, vuoto.colti_carico) == (1, 0)


def test_a_pari_merito_il_carico_non_supera_il_dieci_per_cento() -> None:
    from datetime import UTC, datetime, timedelta

    from limen.cli.backtest import per_comune

    # Il caso della Liguria (C9): quasi tutti i comuni-giorno sul tetto del
    # cancello, 0,34. La soglia «per quota» li accendeva tutti.
    ore = [datetime(2019, 11, 1, tzinfo=UTC) + timedelta(hours=h) for h in range(96)]
    orario = {f"c{k}": [0.34] * 96 for k in range(9)} | {"alto": [0.6] * 96}
    c = per_comune(orario, ore, {"alto": ore[90]}, soglia_classe=0.35, finestra_ore=72, carico=0.1)
    assert c.soglia_carico == 0.6
    assert c.carico_effettivo <= 0.1 + 1e-9
    assert c.colti_carico == 1
    tutti_pari = {f"c{k}": [0.34] * 96 for k in range(10)}
    nessuna = per_comune(
        tutti_pari, ore, {"c0": ore[90]}, soglia_classe=0.35, finestra_ore=72, carico=0.1
    )
    assert nessuna.soglia_carico == float("inf")
    assert (nessuna.carico_effettivo, nessuna.colti_carico) == (0.0, 0)


def test_il_report_per_comune_dice_il_traguardo() -> None:
    from limen.cli.backtest import PerComune, _righe_comuni
    from limen.core.scoring.regional_thresholds import MetricaComuni

    metro = MetricaComuni(finestra_ore=72, carico_massimo=0.10, obiettivo=0.90)
    righe = _righe_comuni(PerComune(10, 4, 0.3, 0.52, 9, 0.1), metro)
    assert any("90.00% (9)" in r and r.endswith("**PASS**") for r in righe)
    righe = _righe_comuni(PerComune(10, 4, 0.3, 0.52, 3, 0.1), metro)
    assert righe[-2].endswith("**FAIL**")
    # Colto tutto, ma con tutti i comuni-giorno accesi a pari merito: FAIL.
    righe = _righe_comuni(PerComune(10, 10, 1.0, 0.5, 10, 1.0), metro)
    assert righe[-2].endswith("**FAIL**")


def test_i_comuni_mancati_dicono_perche() -> None:
    """#712: per ogni comune sotto Moderato in tutta la finestra, la causa."""
    from datetime import UTC, datetime, timedelta

    from limen.cli.backtest import DiagnosiComune, _righe_mancati, per_comune

    ore = [datetime(2019, 11, 1, tzinfo=UTC) + timedelta(hours=h) for h in range(48)]
    frana = ore[40]

    def diag(innesco: float, *, senza_riferimento: bool = False) -> DiagnosiComune:
        return DiagnosiComune(
            [innesco] * 48, [0.6] * 48, [0.2] * 48, senza_riferimento=senza_riferimento
        )

    orario = {c: [0.30] * 48 for c in ("asciutto", "chiuso", "aperto", "senzarif", "colto")}
    orario["colto"][30] = 0.5
    diagnosi = {
        "asciutto": diag(0.0),
        "chiuso": diag(0.4),
        "aperto": diag(0.9),
        "senzarif": diag(0.9, senza_riferimento=True),
        "colto": diag(0.9),
    }
    c = per_comune(
        orario,
        ore,
        dict.fromkeys(orario, frana),
        soglia_classe=0.35,
        finestra_ore=72,
        carico=0.10,
        diagnosi=diagnosi,
        cancello_soglia=0.6,
    )
    assert {m.comune: m.causa for m in c.mancati} == {
        "asciutto": "pioggia assente",
        "chiuso": "cancello chiuso",
        "aperto": "cancello aperto, punteggio basso",
        "senzarif": "punteggio basso (senza cancello)",
    }
    assert all((m.punteggio, m.s, m.m) == (0.30, 0.6, 0.2) for m in c.mancati)
    righe = _righe_mancati(c.mancati, "72 h")
    assert righe[0] == "### Comuni mancati ≥ Moderato entro 72 h: 4"
    assert "| chiuso | 2019-11-02 16:00 | 0.300 | 0.600 | 0.200 | 0.40 | cancello chiuso |" in righe
    # Senza diagnosi (lo sfidante ML) nessuna tabella.
    senza = per_comune(
        orario, ore, {"chiuso": frana}, soglia_classe=0.35, finestra_ore=72, carico=0.1
    )
    assert senza.mancati == ()


def test_la_precisione_di_data_ha_la_sua_scala() -> None:
    from limen.cli.backtest import PRECISIONI_DATA

    assert precisioni_fino_a("T2", PRECISIONI_DATA) == ["T1", "T2"]
    assert descrivi_verita(None, None, ["T1", "T2"], 24.0) == (
        "ogni precisione; ogni sorgente; data T2 o migliore; date senza ora ±24 h"
    )


def test_una_data_senza_ora_allarga_la_finestra_ai_due_capi() -> None:
    """#668: una frana datata al giorno sta a mezzanotte, ma può essere caduta
    la sera. Con ±24 h vale l'allerta di dodici ore dopo e quella di 130 ore
    prima; senza tolleranza nessuna delle due, e una cella con l'ora nota non
    cambia."""
    from datetime import UTC, datetime, timedelta

    from limen.cli.backtest import _match_truth

    evento = datetime(2019, 11, 24, tzinfo=UTC)
    verita = {"senza_ora": evento, "con_ora": evento}
    allerte = {
        "senza_ora": [evento + timedelta(hours=12)],
        "con_ora": [evento + timedelta(hours=12)],
    }
    assert _match_truth(allerte, verita, lead_max_hours=120.0) == (0, 2, [])
    hits, misses, leads = _match_truth(
        allerte, verita, lead_max_hours=120.0, tolleranza={"senza_ora": 24.0}
    )
    assert (hits, misses, leads) == (1, 1, [0.0])
    prima = {"senza_ora": [evento - timedelta(hours=130)]}
    assert _match_truth(
        prima, {"senza_ora": evento}, lead_max_hours=120.0, tolleranza={"senza_ora": 24.0}
    ) == (1, 0, [130.0])


def test_la_scelta_dell_evento_si_cambia_solo_per_il_backtest() -> None:
    from limen.cli.backtest import con_scelta_evento
    from limen.core.scoring.regional_thresholds import load_regional_thresholds

    yaml = load_regional_thresholds()
    forte = con_scelta_evento(yaml, "piu_forte")
    assert forte.caine.event_reconstruction.scelta_evento == "piu_forte"
    assert yaml.caine.event_reconstruction.scelta_evento == "ultimo"
    assert forte.classes == yaml.classes
