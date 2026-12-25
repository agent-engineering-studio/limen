"""Contratto del profilo meteo nella prima installazione isolata.

Docker, stack e canary finti: nessun accesso alla rete o al server reale.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

_RADICE = Path(__file__).resolve().parents[2]


def _eseguibile(percorso: Path, testo: str) -> None:
    percorso.write_text(f"#!/bin/sh\n{testo}\n")
    percorso.chmod(percorso.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    dove = tmp_path / "clone"
    scripts = dove / "scripts"
    scripts.mkdir(parents=True)
    for nome in ("nuovo_host.sh", "env.sh"):
        shutil.copy(_RADICE / "scripts" / nome, scripts)
    (dove / ".env").write_text(
        f"DATA_ROOT={tmp_path / 'dati'}\n"
        "LIMEN_DOMINIO=limen.example.org\n"
        "PUBBLICO__URL=https://limen.example.org\n"
        "OPENMETEO__PROFILE=public\n"
        + "".join(
            f"{nome}={'a' * 48}\n"
            for nome in (
                "DB__TILES_PASSWORD",
                "DB__LAB_PASSWORD",
                "DB__LAB_AGENTS_PASSWORD",
                "INSTALLAZIONE__TOKEN",
            )
        )
    )
    _eseguibile(scripts / "stack.sh", 'echo STACK "$@"')
    _eseguibile(
        scripts / "weather_profile.sh",
        'echo CANARY "$@"\nexit "${CANARY_ESITO:-1}"',
    )
    finti = tmp_path / "finti"
    finti.mkdir()
    _eseguibile(
        finti / "docker",
        """case "$*" in
  *"config --environment"*) cat .env ;;
  *pg_test_fsync*) echo "fdatasync 1000 us/op" ;;
  *"--entrypoint id"*) echo 1000 ;;
  exec*) echo VERIFICA "$@" ;;
esac
exit 0""",
    )
    return dove


@pytest.mark.parametrize("esito_canary", [0, 1])
@pytest.mark.parametrize("profilo_precedente", ["public", "autonomous"])
def test_installazione_autonomous_richiede_canary(
    clone: Path, esito_canary: int, profilo_precedente: str
) -> None:
    env = clone / ".env"
    env.write_text(
        env.read_text().replace(
            "OPENMETEO__PROFILE=public", f"OPENMETEO__PROFILE={profilo_precedente}"
        )
    )
    ambiente = os.environ | {
        "PATH": f"{clone.parent / 'finti'}:{os.environ['PATH']}",
        "HOME": str(clone.parent),
        "NUOVO_HOST_DISCO_GB": "0",
        "NUOVO_HOST_FSYNC_MS_MAX": "20",
        "LIMEN_WEATHER_PROFILE": "autonomous",
        "CANARY_ESITO": str(esito_canary),
    }
    risultato = subprocess.run(
        ["bash", "scripts/nuovo_host.sh", "--solo-stack"],
        cwd=clone,
        env=ambiente,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    assert "CANARY autonomous" in risultato.stdout, risultato.stdout + risultato.stderr
    if esito_canary:
        assert risultato.returncode != 0
        assert "profilo meteo autonomous non attivato" in risultato.stderr
        assert "Fatto." not in risultato.stdout
        assert "VERIFICA" not in risultato.stdout
        assert "STACK up" not in risultato.stdout
        assert f"OPENMETEO__PROFILE={profilo_precedente}" in env.read_text()
    else:
        assert risultato.returncode == 0, risultato.stderr
        assert "VERIFICA exec limen-core limen data-status" in risultato.stdout
        assert "Fatto." in risultato.stdout
        assert risultato.stdout.index("CANARY autonomous") < risultato.stdout.index("STACK up")
