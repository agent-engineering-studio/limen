"""Il laboratorio segue main da solo (#866): aspetta le migrazioni del suo codice."""

from __future__ import annotations

import os
import subprocess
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


@pytest.mark.parametrize("env", ["file", "link", "link_rotto"])
def test_l_aggiornatore_legge_gli_stessi_env_degli_script(tmp_path: Path, env: str) -> None:
    """`env/` sta accanto al `.env` vero, come in `scripts/env.sh`. Con un `.env`
    collegato fuori dal montaggio non si ricrea niente: con i default di compose
    il laboratorio girerebbe da proprietario del database."""
    radice = Path(__file__).resolve().parents[2]
    repo, finti = tmp_path / "repo", tmp_path / "finti"
    (repo / "env").mkdir(parents=True)
    finti.mkdir()
    (repo / "env" / "lab.env").write_text("LAB__APPLY=true\n")
    contesto = repo / "env" / "lab.env"
    if env == "file":
        (repo / ".env").write_text("X=1\n")
    elif env == "link":
        contesto = repo / "segreti" / "env" / "lab.env"
        contesto.parent.mkdir(parents=True)
        contesto.write_text("LAB__APPLY=false\n")
        (repo / "segreti" / "main.env").write_text("X=1\n")
        (repo / ".env").symlink_to("segreti/main.env")
    else:
        (repo / ".env").symlink_to(tmp_path / "non-montato")
    (finti / "docker").write_text(
        f"""#!/bin/sh
echo "$@" >> {tmp_path}/chiamate
case "$1" in image) echo nuova ;; inspect) echo vecchia ;; exec) echo 0 ;; esac
"""
    )
    (finti / "sleep").write_text("#!/bin/sh\nkill $PPID\n")
    for f in finti.iterdir():
        f.chmod(0o755)
    esito = subprocess.run(
        ["sh", str(radice / "infra/docker/lab-updater.sh")],
        env={
            "PATH": f"{finti}:{os.environ['PATH']}",
            "LIMEN_REPO_DIR": str(repo),
            "LIMEN_LAB_IMAGE_TAG": "latest",
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    compose = [
        r for r in (tmp_path / "chiamate").read_text().splitlines() if r.startswith("compose")
    ]
    if env != "link_rotto":
        assert len(compose) == 1
        atteso = f"compose --env-file {contesto.resolve()} --env-file .env "
        assert compose[0].startswith(atteso)
    else:
        assert compose == []
        assert ".env non leggibile" in esito.stderr
