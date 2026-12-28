"""``scripts/red_green.sh``: la prova di una correzione vale solo se il test era rosso prima."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts/red_green.sh"
TEST = "tests/test_a.py"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    radice = tmp_path / "repo"
    (radice / "src/pacco").mkdir(parents=True)
    (radice / "tests").mkdir()
    (radice / "src/pacco/__init__.py").write_text("def doppio(x):\n    return x + 2\n")
    _git(radice, "init", "-q", "-b", "main")
    _git(radice, "add", "-A")
    _git(radice, "commit", "-q", "-m", "col bug")
    _git(radice, "checkout", "-q", "-b", "fix")
    ora = "def doppio(x):\n    return x * 2\ndef triplo(x):\n    return x * 3\n"
    (radice / "src/pacco/__init__.py").write_text(ora)
    return radice


def _ambiente() -> dict[str, str]:
    pulito = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PYTEST_", "COV_"))}
    return {**pulito, "LIMEN_PYTHON": sys.executable}


def _git(radice: Path, *args: str) -> None:
    nome = ["-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "-C", str(radice), *nome, *args], check=True, env=_ambiente())


@pytest.mark.parametrize(
    ("corpo", "uscita", "testo"),
    [
        ("from pacco import doppio\ndef test_a():\n    assert doppio(5) == 10\n", 0, "VERDE"),
        # Verde anche col bug: non lo prova.
        ("from pacco import doppio\ndef test_a():\n    assert doppio(2) == 4\n", 1, "non prova"),
        # Rosso per un import che manca: non prova niente.
        ("from pacco import nuova\ndef test_a():\n    assert nuova()\n", 1, "non prova"),
        # Lo stesso, dentro il test: la funzione è nuova, non sbagliata.
        ("import pacco\ndef test_a():\n    assert pacco.triplo(1) == 3\n", 1, "non prova"),
        # Rosso prima e ancora rosso.
        ("from pacco import doppio\ndef test_a():\n    assert doppio(5) == 11\n", 1, "è rosso"),
    ],
)
def test_vale_solo_rosso_prima_e_verde_ora(repo: Path, corpo: str, uscita: int, testo: str) -> None:
    (repo / TEST).write_text(corpo)
    esito = subprocess.run(
        [str(SCRIPT), TEST], cwd=repo, env=_ambiente(), capture_output=True, text=True, check=False
    )
    assert esito.returncode == uscita, esito.stdout + esito.stderr
    assert testo in esito.stdout
    lista = ["git", "-C", str(repo), "worktree", "list"]
    rimasti = subprocess.run(lista, capture_output=True, text=True, check=True, env=_ambiente())
    assert len(rimasti.stdout.splitlines()) == 1


def test_un_file_che_non_c_e_non_e_una_prova(repo: Path) -> None:
    comando = [str(SCRIPT), "tests/test_assente.py"]
    esito = subprocess.run(comando, cwd=repo, env=_ambiente(), capture_output=True, check=False)
    assert esito.returncode == 2
