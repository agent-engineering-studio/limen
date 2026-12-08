"""Il laboratorio segue main da solo (#866): aspetta le migrazioni del suo codice."""

from __future__ import annotations

from pathlib import Path
from typing import Any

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
    compose = yaml.safe_load((radice / "infra/docker/docker-compose.backend.yml").read_text())
    agg = compose["services"]["lab-updater"]
    assert agg["profiles"] == ["lab-follows-main"]
    script = (radice / "infra/docker/lab-updater.sh").read_text()
    assert "up -d --no-deps lab lab-api\n" in script
    assert "stato = 'in_corso'" in script


def test_lab_agents_segue_il_tag_di_core_non_quello_del_laboratorio() -> None:
    # R39: scrive testo pubblico contro lo schema di core, cambia col deploy.
    radice = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((radice / "infra/docker/docker-compose.backend.yml").read_text())
    image = compose["services"]["lab-agents"]["image"]
    assert image == compose["services"]["core"]["image"]
    assert "LIMEN_LAB_IMAGE_TAG" not in image
    script = (radice / "infra/docker/lab-updater.sh").read_text()
    assert "lab-agents" not in script.split("up -d --no-deps", 1)[1].split("\n", 1)[0]
