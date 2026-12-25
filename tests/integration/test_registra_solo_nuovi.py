"""`record-verification --new-only`: l'attività non sorvegliata del fact check."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from limen.cli import registra_verifica
from limen.cli.seed import run as run_seed
from limen.data.db import acquire
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration


def _file(tmp_path: Path, slug: str, quando: str, **misura: Any) -> str:
    p = tmp_path / f"{slug}.json"
    p.write_text(
        json.dumps(
            {
                "slug": slug,
                "pericolo": "flood",
                "esito": "anticipata",
                "evento": {
                    "quando": quando,
                    "precisione_ora": "T2",
                    "luogo": "x",
                    "comuni": ["999301"],
                },
                "fonti": [{"testata": "t"}],
                "misura": {"evento": quando, "storico_dal": None, **misura},
            }
        ),
        encoding="utf-8",
    )
    return str(p)


async def test_non_migra_non_riscrive_e_l_esito_e_della_regola(
    reset_db: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await run_seed(only=[SEED_SMALL_AOI])

    async def vietato(*_a: Any, **_k: Any) -> None:
        raise AssertionError("l'attività non sorvegliata non applica migrazioni")

    monkeypatch.setattr(registra_verifica, "run_migrations", vietato)
    primo = _file(tmp_path, "solo-nuovi-a", "2026-12-26T15:00:00+01:00")
    vicino = _file(tmp_path, "solo-nuovi-b", "2026-12-27T09:00:00+01:00")
    lontano = _file(tmp_path, "solo-nuovi-c", "2026-12-28T09:00:00+01:00")
    try:
        assert await registra_verifica.run([primo], solo_nuovi=True) == 0
        assert await registra_verifica.run([primo, vicino, lontano], solo_nuovi=True) == 0
        async with acquire() as conn:
            righe = await conn.fetch(
                "SELECT slug, esito, verificato_at = aggiornato_at AS intatta"
                " FROM verifiche_eventi WHERE slug LIKE 'solo-nuovi-%' ORDER BY slug"
            )
        assert [tuple(r) for r in righe] == [
            ("solo-nuovi-a", "non_verificabile", True),
            ("solo-nuovi-c", "non_verificabile", True),
        ]
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM verifiche_eventi WHERE slug LIKE 'solo-nuovi-%'")


async def test_una_misura_monca_non_scrive_niente(tmp_path: Path) -> None:
    p = Path(_file(tmp_path, "monca", "2026-12-26T15:00:00+01:00"))
    dati = json.loads(p.read_text(encoding="utf-8"))
    del dati["misura"]["evento"]
    p.write_text(json.dumps(dati), encoding="utf-8")
    assert await registra_verifica.run([str(p)], solo_nuovi=True) == 2
