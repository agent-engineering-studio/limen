"""``limen production-check`` legge gli eventi attraverso le correzioni (#866, #978).

Una correzione di ``event_corrections`` (comune, data, doppione) cambia quello
che il controllo conta, come per ogni altro consumatore del catalogo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from limen.cli import production_check as pc
from limen.core import lab_checks as lc
from limen.core import lab_maturity
from limen.core.catalogo_verita import configurazione
from limen.core.event_corrections import Correction
from limen.core.models.hazard import HazardType
from limen.data.repos.verifiche_eventi_repo import RigaVerifica

_START = datetime(2026, 12, 1, tzinfo=UTC)
_END = datetime(2026, 12, 8, tzinfo=UTC)
_CFG = configurazione()


def _riga(
    slug: str, comuni: tuple[str, ...], quando: datetime, hazard: HazardType = HazardType.LANDSLIDE
) -> RigaVerifica:
    return RigaVerifica(
        slug=slug,
        hazard=hazard,
        esito="anticipata",
        evento_at=quando,
        luogo=slug,
        anticipo_ore_moderato=None,
        anticipo_ore_alto=None,
        classe_prevista_max=None,
        fondo_classe_max=None,
        fondo_giorni_moderato=None,
        comuni=comuni,
        precisione_ora="T1",
    )


_D3 = datetime(2026, 12, 3, 12, tzinfo=UTC)
_D5 = datetime(2026, 12, 5, 12, tzinfo=UTC)

_RIGHE = [
    _riga("frana-a", ("001", "002"), _D3),
    _riga("frana-b", ("003",), _D5),
    _riga("frana-fuori", ("004",), _END + timedelta(days=3)),
    _riga("frana-senza", (), _D3),
    _riga("piena-c", ("010", "011"), _D3, HazardType.FLOOD),
]


def _comuni(corrections: list[Correction], hazard: HazardType = HazardType.LANDSLIDE) -> set[str]:
    pairs, _ = pc.corrected_pairs(_RIGHE, hazard, _START, _END, corrections, _CFG)
    return {f"{p.slug}@{p.istat_code}" for p in pairs}


def test_without_corrections_every_comune_of_the_window() -> None:
    pairs, unattributable = pc.corrected_pairs(_RIGHE, HazardType.LANDSLIDE, _START, _END, [], _CFG)
    assert {f"{p.slug}@{p.istat_code}" for p in pairs} == {
        "frana-a@001",
        "frana-a@002",
        "frana-b@003",
    }
    assert unattributable == ["frana-senza"]
    assert _comuni([], HazardType.FLOOD) == {"piena-c@010", "piena-c@011"}


def test_corrected_comune_moves_the_landslide() -> None:
    c = Correction(
        HazardType.LANDSLIDE, "stampa:stampa:frana-a", "istat_code", "009", region="it-x", id=1
    )
    assert _comuni([c]) == {"frana-a@009", "frana-b@003"}


def test_corrected_comune_moves_one_comune_of_a_flood() -> None:
    c = Correction(
        HazardType.FLOOD, "cronaca:piena-c:011", "istat_code", "012", region="it-x", id=2
    )
    assert _comuni([c], HazardType.FLOOD) == {"piena-c@010", "piena-c@012"}


def test_duplicate_counts_once() -> None:
    c = Correction(
        HazardType.LANDSLIDE, "stampa:stampa:frana-b", "duplicate_of", "stampa:stampa:frana-a", id=3
    )
    assert _comuni([c]) == {"frana-a@001", "frana-a@002"}


def test_corrected_date_moves_events_across_the_window() -> None:
    fuori = Correction(
        HazardType.LANDSLIDE, "stampa:stampa:frana-b", "occurred_at", _END + timedelta(days=1), id=4
    )
    dentro = Correction(HazardType.LANDSLIDE, "stampa:stampa:frana-fuori", "occurred_at", _D5, id=5)
    assert _comuni([fuori, dentro]) == {"frana-a@001", "frana-a@002", "frana-fuori@004"}
    pairs, _ = pc.corrected_pairs(_RIGHE, HazardType.LANDSLIDE, _START, _END, [dentro], _CFG)
    assert next(p for p in pairs if p.slug == "frana-fuori").evento_at == _D5


def test_latest_correction_wins_and_a_revert_restores() -> None:
    via = Correction(
        HazardType.LANDSLIDE, "stampa:stampa:frana-a", "istat_code", "009", region="it-x", id=6
    )
    ritorno = Correction(
        HazardType.LANDSLIDE, "stampa:stampa:frana-a", "istat_code", "001", region="it-x", id=7
    )
    assert _comuni([via]) == {"frana-a@009", "frana-b@003"}
    assert _comuni([via, ritorno]) == {"frana-a@001", "frana-a@002", "frana-b@003"}


async def test_correction_changes_the_comune_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """Il comune 009 è preso, 001 e 002 mancati: spostare la frana cambia la quota."""
    esiti = {"009": ("anticipata", 30.0), "001": ("mancata", None), "002": ("mancata", None)}

    async def misura(*, comuni: list[str], **_: Any) -> dict[str, Any]:
        return {"istat": comuni[0]}

    monkeypatch.setattr(pc.anticipo_repo, "misura", misura)
    monkeypatch.setattr(pc, "esito", lambda m: (esiti.get(m["istat"], ("mancata", None))[0], ""))

    def sopra(m: dict[str, Any]) -> tuple[float, Any] | None:
        ore = esiti.get(m["istat"], ("mancata", None))[1]
        return None if ore is None else (ore, None)

    monkeypatch.setattr(pc, "anticipo_sopra_fondo", sopra)

    async def conta(corrections: list[Correction]) -> tuple[int, int]:
        coppie, _ = pc.corrected_pairs(
            _RIGHE, HazardType.LANDSLIDE, _START, _END, corrections, _CFG
        )
        a = lc.anticipated_summary(
            lc.comune_summaries(await pc.pairs_of(coppie, HazardType.LANDSLIDE), 72), 0
        )
        return a.hits, a.misses

    assert await conta([]) == (0, 3)
    c = Correction(
        HazardType.LANDSLIDE, "stampa:stampa:frana-a", "istat_code", "009", region="it-x", id=8
    )
    assert await conta([c]) == (1, 1)


def test_hit_window_is_the_shared_definition() -> None:
    """«Preso» = anticipo ≤ 72 h, la stessa funzione di ``lab_maturity.is_hit``."""
    assert lc.within_hit_window is lab_maturity.within_hit_window
    assert lc.pair_status(lc.PairEvidence("e", "A", "anticipata", 72.0), 72) == "hit"
    assert lc.pair_status(lc.PairEvidence("e", "A", "anticipata", 72.5), 72) == "miss"
    cfg = lab_maturity.config()
    assert lab_maturity.is_hit(lab_maturity.Outcome("anticipata", 72.0, None), cfg)
    assert not lab_maturity.is_hit(lab_maturity.Outcome("anticipata", 72.5, None), cfg)
