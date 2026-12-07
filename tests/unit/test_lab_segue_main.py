"""Il laboratorio segue main da solo (#866): aspetta le migrazioni del suo codice."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from limen.data import migrate


class _Conn:
    def __init__(self, fatte: list[str]) -> None:
        self.fatte = fatte

    async def fetch(self, _sql: str) -> list[dict[str, Any]]:
        return [{"name": n} for n in self.fatte]


async def test_un_codice_piu_nuovo_del_database_aspetta_le_migrazioni() -> None:
    tutte = [n for n, _ in migrate._discover_migrations()]
    assert await migrate.migrazioni_mancanti(_Conn(tutte)) == []  # type: ignore[arg-type]  # finto, solo fetch
    assert await migrate.migrazioni_mancanti(_Conn(tutte[:-1])) == [tutte[-1]]  # type: ignore[arg-type]


def test_l_aggiornatore_tocca_solo_il_laboratorio() -> None:
    radice = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((radice / "infra/docker/docker-compose.demo.yml").read_text())
    agg = compose["services"]["lab-aggiorna"]
    assert agg["profiles"] == ["lab-segue-main"]
    script = (radice / "infra/docker/lab-aggiorna.sh").read_text()
    assert "up -d --no-deps lab" in script
    assert "stato = 'in_corso'" in script
