"""Il `.env` corto più un file per contesto, `env/*.env`.

I lettori sono due, gli script (`scripts/env.sh`) e `Settings`: devono vedere gli
stessi file e dare lo stesso valore, o una chiave verrebbe ignorata in silenzio.
"""

import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

_RADICE = Path(__file__).resolve().parents[2]
_MODELLI = [_RADICE / ".env.example", *sorted((_RADICE / "env").glob("*.env.example"))]
_CHIAVE = re.compile(r"^(#?) ?([A-Z][A-Z0-9_]+)=", re.M)


def test_ogni_chiave_sta_in_un_modello_solo() -> None:
    dove = Counter(
        k for m in _MODELLI for k in {k for _, k in _CHIAVE.findall(m.read_text(encoding="utf-8"))}
    )
    assert not [k for k, n in dove.items() if n > 1]


def test_copiare_un_modello_di_contesto_non_cambia_niente() -> None:
    accese = [
        (m.name, k)
        for m in _MODELLI[1:]
        for spenta, k in _CHIAVE.findall(m.read_text(encoding="utf-8"))
        if not spenta
    ]
    assert accese == []


def test_il_env_example_elenca_ogni_contesto() -> None:
    testo = _MODELLI[0].read_text(encoding="utf-8")
    elencati = set(re.findall(r"^#   env/([a-z-]+) ", testo, re.M))
    assert elencati == {m.name.removesuffix(".env.example") for m in _MODELLI[1:]}


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    dove = tmp_path / "limen"
    shutil.copytree(_RADICE / "scripts", dove / "scripts")
    (dove / "env").mkdir()
    (dove / ".env").write_text("LOG_LEVEL=ERROR\nALERT__TOP_K=7\n")
    (dove / "env" / "alerts.env").write_text("ALERT__TOP_K=9\nALERT__DEDUP_WINDOW_MINUTES=33\n")
    (dove / "env" / "weather.env").write_text("NOWCAST__MIN_PIXELS=8\n")
    (dove / "env" / "lab.env.example").write_text("LOG_LEVEL=DEBUG\n")
    return dove


def _leggi(clone: Path, nome: str, radice: str = ".") -> str:
    return subprocess.run(
        ["bash", "-euo", "pipefail", "-c", f'. scripts/env.sh; env_leggi "{radice}" {nome}'],
        cwd=clone,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def test_script_e_settings_danno_lo_stesso_valore(clone: Path) -> None:
    ambiente = {k: v for k, v in os.environ.items() if "__" not in k and k != "LOG_LEVEL"}
    codice = (
        "from limen.config.settings import Settings; s = Settings();"
        "print(s.log_level, s.alert.top_k, s.alert.dedup_window_minutes, s.nowcast.min_pixels)"
    )
    esito = subprocess.run(
        [sys.executable, "-c", codice],
        cwd=clone,
        env=ambiente,
        capture_output=True,
        text=True,
        check=True,
    )
    nomi = (
        "LOG_LEVEL",
        "ALERT__TOP_K",
        "ALERT__DEDUP_WINDOW_MINUTES",
        "NOWCAST__MIN_PIXELS",
    )
    assert esito.stdout.split() == ["ERROR", "7", "33", "8"]
    assert [_leggi(clone, n) for n in nomi] == ["ERROR", "7", "33", "8"]


def test_i_knob_di_os_getenv_arrivano_dai_contesti(clone: Path) -> None:
    """`LIMEN_DEM_RASTER` e simili non passano da Settings ma da `_load_dotenv`."""
    (clone / "env" / "static-data.env").write_text("LIMEN_DEM_RASTER=/dtm.tif\n")
    tolte = {"LIMEN_DEM_RASTER", "LIMEN_SENZA_DOTENV"}
    ambiente = {k: v for k, v in os.environ.items() if k not in tolte}
    codice = (
        "import os; from limen.cli.main import _load_dotenv; _load_dotenv();"
        "print(os.environ['LIMEN_DEM_RASTER'])"
    )
    esito = subprocess.run(
        [sys.executable, "-c", codice],
        cwd=clone,
        env=ambiente,
        capture_output=True,
        text=True,
        check=True,
    )
    assert esito.stdout.strip() == "/dtm.tif"


def test_chiave_assente_o_vuota(clone: Path) -> None:
    assert _leggi(clone, "NON_C_E") == ""
    (clone / ".env").write_text("ALERT__TOP_K=\n")
    assert _leggi(clone, "ALERT__TOP_K") == ""


def test_con_il_env_collegato_i_contesti_sono_quelli_del_bersaglio(clone: Path) -> None:
    """Il worktree di produzione ha un link al .env di un altro checkout."""
    produzione = clone.parent / "limen-stack"
    produzione.mkdir()
    (produzione / ".env").symlink_to(clone / ".env")
    assert _leggi(clone, "NOWCAST__MIN_PIXELS", str(produzione)) == "8"
    codice = "from limen.config.settings import Settings; print(Settings().nowcast.min_pixels)"
    ambiente = {k: v for k, v in os.environ.items() if "__" not in k}
    esito = subprocess.run(
        [sys.executable, "-c", codice],
        cwd=produzione,
        env=ambiente,
        capture_output=True,
        text=True,
        check=True,
    )
    assert esito.stdout.strip() == "8"


def test_un_file_senza_a_capo_finale_non_incolla_i_valori(clone: Path) -> None:
    (clone / "env" / "alerts.env").write_text("ALERT__TOP_K=9")
    assert _leggi(clone, "ALERT__TOP_K") == "7"


def test_git_ignora_i_file_veri_e_le_loro_copie() -> None:
    esito = subprocess.run(
        ["git", "check-ignore", "env/ai.env", "env/ai.env.bak", "env/ai.env.example"],
        cwd=_RADICE,
        capture_output=True,
        text=True,
        check=False,
    )
    assert esito.stdout.split() == ["env/ai.env", "env/ai.env.bak"]


def test_opzioni_di_compose_il_env_per_ultimo(clone: Path) -> None:
    esito = subprocess.run(
        ["scripts/env.sh", "args"], cwd=clone, capture_output=True, text=True, check=True
    )
    assert esito.stdout.split()[-1] == "./.env" or esito.stdout.split()[-1].endswith("/.env")
    assert esito.stdout.count("--env-file") == 3
    assert ".example" not in esito.stdout
