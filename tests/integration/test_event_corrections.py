"""Le correzioni del catalogo della verità contro un PostgreSQL vero (#884, migrazione 128)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, cast

import pytest

from limen.cli import lab_azioni
from limen.cli.lab_fingerprint import catalogue_fingerprint
from limen.core.catalogo_verita import configurazione, impronta
from limen.core.event_corrections import CorrectionRejectedError
from limen.core.truth_quality import TruthFilters, build_catalogue, build_catalogue_report
from limen.data.db import acquire
from limen.data.repos import catalogo_verita_repo, event_corrections_repo

pytestmark = pytest.mark.integration

AOI = "ec-aoi"
ONE = "franeitalia:ec-1"
TWO = "franeitalia:ec-2"
FLOOD = "cronaca:ec-v:997001"
WHEN_ONE = datetime(2021, 10, 4, 6, tzinfo=UTC)
WHEN_TWO = datetime(2021, 11, 20, 6, tzinfo=UTC)


async def _clean() -> None:
    # reset_db non svuota landslide_events: le righe del test non restano.
    async with acquire() as conn:
        await conn.execute("DELETE FROM landslide_events WHERE id LIKE 'ec-%'")


@pytest.fixture
async def seeded(reset_db: None, pg_pool: object) -> AsyncIterator[None]:
    await _clean()
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ($1,'EC','region',"
            "ST_Multi(ST_MakeEnvelope(15.0, 37.0, 16.0, 38.0, 4326)))",
            AOI,
        )
        for istat, x in (("997001", 15.0), ("997002", 15.2)):
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1,$1,$2,"
                "ST_Multi(ST_MakeEnvelope($3, 37.0, $4, 37.2, 4326)))",
                istat,
                AOI,
                x,
                x + 0.2,
            )
        await conn.execute(
            "INSERT INTO landslide_events (id, source, event_time, temporal_accuracy,"
            " geographic_accuracy, region, geom) VALUES"
            " ('ec-1','franeitalia',$1,'T1','P1','SI',ST_SetSRID(ST_MakePoint(15.1,37.1),4326)),"
            " ('ec-2','franeitalia',$2,'T1','P1','SI',ST_SetSRID(ST_MakePoint(15.1,37.1),4326))",
            WHEN_ONE,
            WHEN_TWO,
        )
        # Un'alluvione di cronaca su due comuni: può spostarsi solo fra quei due.
        await conn.execute(
            "INSERT INTO verifiche_eventi (slug, hazard_type, esito, evento_at, precisione_ora,"
            " luogo, comuni, misura) VALUES"
            " ('ec-v','flood','mancata',$1,'T2','EC','{997001,997002}','{}')",
            WHEN_ONE,
        )
    try:
        yield
    finally:
        await _clean()


NO_FILTERS = TruthFilters()


async def _catalogue_sig(filters: TruthFilters = NO_FILTERS) -> str:
    cfg = configurazione()
    lettura = await catalogo_verita_repo.leggi()
    return impronta(
        build_catalogue(lettura.segnalazioni, cfg, filters, corrections=lettura.corrections), cfg
    )


async def _log() -> list[dict[str, object]]:
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT event_id, field, old_value::text AS old, new_value::text AS new,"
            " reason, actor FROM event_corrections ORDER BY id"
        )
    return [{**dict(r), "old": json.loads(r["old"]), "new": json.loads(r["new"])} for r in rows]


async def test_correction_logged_with_old_value(seeded: None) -> None:
    await event_corrections_repo.correct_event(
        ONE, "occurred_at", "2021-10-03T18:00:00+00:00", "data della cronaca", "cli:prova"
    )
    await event_corrections_repo.correct_event(
        FLOOD, "istat_code", "997002", "il punto è nell'altro comune", "cli:prova"
    )
    log = await _log()
    assert log == [
        {
            "event_id": ONE,
            "field": "occurred_at",
            "old": WHEN_ONE.isoformat(),
            "new": "2021-10-03T18:00:00+00:00",
            "reason": "data della cronaca",
            "actor": "cli:prova",
        },
        {
            "event_id": FLOOD,
            "field": "istat_code",
            "old": "997001",
            "new": "997002",
            "reason": "il punto è nell'altro comune",
            "actor": "cli:prova",
        },
    ]
    # Le fonti restano come sono arrivate.
    async with acquire() as conn:
        quando = await conn.fetchval("SELECT event_time FROM landslide_events WHERE id='ec-1'")
        comuni = await conn.fetchval("SELECT comuni FROM verifiche_eventi WHERE slug='ec-v'")
    assert quando == WHEN_ONE and comuni == ["997001", "997002"]
    lettura = await catalogo_verita_repo.leggi()
    eventi = build_catalogue(
        lettura.segnalazioni, configurazione(), corrections=lettura.corrections
    )
    frana = next(e for e in eventi if e.chiave == "ec-1")
    assert frana.quando == datetime(2021, 10, 3, 18, tzinfo=UTC)
    alluvione = next(e for e in eventi if e.chiave == "ec-v:997001")
    assert (alluvione.istat, alluvione.regione) == ("997002", AOI)


async def test_istat_code_stays_among_the_comuni_of_the_event(seeded: None) -> None:
    with pytest.raises(CorrectionRejectedError, match="fuori dall'evento"):
        await event_corrections_repo.correct_event(ONE, "istat_code", "997002", "x", "cli:prova")
    with pytest.raises(CorrectionRejectedError, match="comune non noto"):
        await event_corrections_repo.correct_event(FLOOD, "istat_code", "000000", "x", "cli:prova")
    assert await _log() == []


async def test_unknown_field_rejected(seeded: None) -> None:
    with pytest.raises(CorrectionRejectedError, match="campo non correggibile"):
        await event_corrections_repo.correct_event(
            ONE, cast(Any, "comune"), "997002", "x", "cli:prova"
        )
    esito = await lab_azioni.correct_event(ONE, "comune", "997002", "x", "mcp")
    assert esito.code == 2
    assert await _log() == []
    async with acquire() as conn:
        azione = await conn.fetchrow(
            "SELECT actor, target, detail::text AS detail FROM lab_actions"
            " WHERE action = 'lab_correct_event' ORDER BY id DESC LIMIT 1"
        )
    assert azione is not None
    assert (azione["actor"], azione["target"]) == ("mcp", ONE)
    assert json.loads(azione["detail"])["code"] == 2


async def test_catalogue_fingerprint_changes_after_correction(seeded: None) -> None:
    before = await _catalogue_sig()
    lab_before = await catalogue_fingerprint()
    # Con il registro vuoto l'impronta del lab è quella del catalogo, byte per byte.
    assert lab_before == before
    esito = await lab_azioni.correct_event(
        TWO, "duplicate_of", ONE, "stessa frana, data sbagliata", "cli:prova"
    )
    assert esito.code == 0, esito.error
    after = await _catalogue_sig()
    assert after != before
    # La misura successiva (l'impronta dell'esperimento del lab) vede la verità cambiata.
    assert await catalogue_fingerprint() not in (None, lab_before)
    lettura = await catalogo_verita_repo.leggi()
    eventi = build_catalogue(
        lettura.segnalazioni, configurazione(), corrections=lettura.corrections
    )
    mie = [e for e in eventi if e.regione == AOI and e.hazard.value == "landslide"]
    assert [e.chiave for e in mie] == ["ec-1"] and mie[0].segnalazioni == 2


async def test_independent_only_honours_the_correction(
    seeded: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R25b: `independent` è l'indipendenza della fonte, quella del filtro."""
    monkeypatch.setenv("LIMEN_TRUTH_INDEPENDENT_ONLY", "1")
    monkeypatch.setenv("LIMEN_TRUTH_MIN_QUALITY", "")
    filters = TruthFilters.from_env()
    before_filtered = await _catalogue_sig(filters)
    before_plain = await _catalogue_sig()
    lab_before = await catalogue_fingerprint()
    await event_corrections_repo.correct_event(
        ONE, "independent", False, "la segnalazione ricopia NR", "cli:prova"
    )
    assert await _log() == [
        {
            "event_id": ONE,
            "field": "independent",
            "old": True,
            "new": False,
            "reason": "la segnalazione ricopia NR",
            "actor": "cli:prova",
        }
    ]
    lettura = await catalogo_verita_repo.leggi()
    eventi = build_catalogue(
        lettura.segnalazioni, configurazione(), filters, corrections=lettura.corrections
    )
    chiavi = {e.chiave for e in eventi if e.regione == AOI}
    assert "ec-1" not in chiavi and "ec-2" in chiavi
    assert await _catalogue_sig(filters) != before_filtered
    # Senza filtro il catalogo non cambia, ma l'impronta del lab sì.
    assert await _catalogue_sig() == before_plain
    assert await catalogue_fingerprint() != lab_before


async def test_revert_restores_the_catalogue(seeded: None) -> None:
    before = await _catalogue_sig()
    await event_corrections_repo.correct_event(
        TWO, "duplicate_of", ONE, "sembrava la stessa", "cli:prova"
    )
    assert await _catalogue_sig() != before
    await event_corrections_repo.correct_event(
        TWO, "duplicate_of", None, "sono due frane", "cli:prova"
    )
    assert await _catalogue_sig() == before
    log = await _log()
    assert [(r["old"], r["new"]) for r in log] == [(None, ONE), (ONE, None)]


async def test_a_lost_target_keeps_the_event_and_is_reported(seeded: None) -> None:
    await event_corrections_repo.correct_event(TWO, "duplicate_of", ONE, "doppione", "cli:prova")
    async with acquire() as conn:
        await conn.execute("DELETE FROM landslide_events WHERE id = 'ec-1'")
    lettura = await catalogo_verita_repo.leggi()
    corretto = build_catalogue_report(
        lettura.segnalazioni, configurazione(), corrections=lettura.corrections
    )
    assert "ec-2" in {e.chiave for e in corretto.events}
    assert len(corretto.corrections.orphaned) == 1


async def test_a_malformed_row_is_skipped_not_fatal(seeded: None) -> None:
    async with acquire() as conn:
        bad = await conn.fetchval(
            "INSERT INTO event_corrections (hazard_type, event_id, field, old_value, new_value,"
            " reason, actor) VALUES ('landslide', $1, 'occurred_at', '\"2021-10-04\"',"
            " '\"non è una data\"', 'x', 'cli:prova') RETURNING id",
            ONE,
        )
        with pytest.raises(Exception, match="event_corrections_value_type"):
            await conn.execute(
                "INSERT INTO event_corrections (hazard_type, event_id, field, old_value,"
                " new_value, reason, actor) VALUES ('landslide', $1, 'independent', 'true',"
                " '\"no\"', 'x', 'cli:prova')",
                ONE,
            )
    lettura = await catalogo_verita_repo.leggi()
    assert lettura.invalid_corrections == (bad,)
    assert lettura.corrections == ()
    assert await catalogue_fingerprint() is not None


async def test_the_ai_cannot_move_a_date_beyond_the_cap(seeded: None) -> None:
    with pytest.raises(CorrectionRejectedError, match="serve una persona"):
        await event_corrections_repo.correct_event(
            ONE, "occurred_at", "2021-10-10T06:00:00+00:00", "x", "ai:raccolta"
        )
    await event_corrections_repo.correct_event(
        ONE, "occurred_at", "2021-10-10T06:00:00+00:00", "verificato", "cli:gz"
    )
    assert len(await _log()) == 1


async def test_duplicate_of_self_rejected(seeded: None) -> None:
    with pytest.raises(CorrectionRejectedError, match="sé stesso"):
        await event_corrections_repo.correct_event(ONE, "duplicate_of", ONE, "x", "cli:prova")
    assert await _log() == []


async def test_unknown_event_rejected(seeded: None) -> None:
    with pytest.raises(CorrectionRejectedError, match="non nel catalogo"):
        await event_corrections_repo.correct_event(
            "franeitalia:non-ce", "independent", True, "x", "cli:prova"
        )
    esito = await lab_azioni.correct_event("franeitalia:non-ce", "independent", "true", "x", "mcp")
    assert esito.code == 2
    assert await _log() == []


async def test_lab_roles_can_read_and_insert(seeded: None) -> None:
    async with acquire() as conn:
        for ruolo in ("limen_lab", "limen_lab_agents"):
            assert await conn.fetchval(
                "SELECT has_table_privilege($1, 'public.event_corrections', 'SELECT')", ruolo
            )
            # INSERT è per colonna: `at` e `id` restano del database.
            assert await conn.fetchval(
                "SELECT has_column_privilege($1, 'public.event_corrections', 'reason', 'INSERT')",
                ruolo,
            )
            assert not await conn.fetchval(
                "SELECT has_column_privilege($1, 'public.event_corrections', 'at', 'INSERT')",
                ruolo,
            )
            assert not await conn.fetchval(
                "SELECT has_table_privilege($1, 'public.event_corrections', 'UPDATE')", ruolo
            )
            assert await conn.fetchval(
                "SELECT has_sequence_privilege($1, 'public.event_corrections_id_seq', 'USAGE')",
                ruolo,
            )
