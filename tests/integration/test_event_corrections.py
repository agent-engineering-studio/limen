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
from limen.core.truth_quality import build_catalogue
from limen.data.db import acquire
from limen.data.repos import catalogo_verita_repo, event_corrections_repo

pytestmark = pytest.mark.integration

AOI = "ec-aoi"
ONE = "franeitalia:ec-1"
TWO = "franeitalia:ec-2"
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
    try:
        yield
    finally:
        await _clean()


async def _catalogue_sig() -> str:
    cfg = configurazione()
    lettura = await catalogo_verita_repo.leggi()
    return impronta(
        build_catalogue(lettura.segnalazioni, cfg, corrections=lettura.corrections), cfg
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
        ONE, "istat_code", "997002", "il punto è sul confine", "ai:raccolta"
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
            "event_id": ONE,
            "field": "istat_code",
            "old": "997001",
            "new": "997002",
            "reason": "il punto è sul confine",
            "actor": "ai:raccolta",
        },
    ]
    # Le fonti restano come sono arrivate.
    async with acquire() as conn:
        quando = await conn.fetchval("SELECT event_time FROM landslide_events WHERE id='ec-1'")
    assert quando == WHEN_ONE
    lettura = await catalogo_verita_repo.leggi()
    eventi = build_catalogue(
        lettura.segnalazioni, configurazione(), corrections=lettura.corrections
    )
    mio = next(e for e in eventi if e.chiave == "ec-1")
    assert (mio.quando, mio.istat, mio.regione) == (
        datetime(2021, 10, 3, 18, tzinfo=UTC),
        "997002",
        AOI,
    )


async def test_unknown_field_rejected(seeded: None) -> None:
    with pytest.raises(CorrectionRejectedError, match="campo non correggibile"):
        await event_corrections_repo.correct_event(
            ONE,
            cast(Any, "comune"),
            "997002",
            "x",
            "cli:prova",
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
    assert await catalogue_fingerprint() == before
    esito = await lab_azioni.correct_event(
        TWO, "duplicate_of", ONE, "stessa frana, data sbagliata", "cli:prova"
    )
    assert esito.code == 0, esito.error
    after = await _catalogue_sig()
    assert after != before
    # La misura successiva (l'impronta dell'esperimento del lab) vede la verità cambiata.
    assert await catalogue_fingerprint() == after
    lettura = await catalogo_verita_repo.leggi()
    eventi = build_catalogue(
        lettura.segnalazioni, configurazione(), corrections=lettura.corrections
    )
    mie = [e for e in eventi if e.regione == AOI]
    assert [e.chiave for e in mie] == ["ec-1"] and mie[0].segnalazioni == 2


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
