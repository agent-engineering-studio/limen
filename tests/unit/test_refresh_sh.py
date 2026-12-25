"""L'aggiornamento quotidiano: ``scripts/refresh.sh`` e la pubblicazione senza domande.

``docker``, ``gh``, ``curl`` e ``limen`` sono finti: niente esce dalla macchina.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.demo_di_prova import scrivi_dati

_RADICE = Path(__file__).resolve().parents[2]


def _programma(percorso: Path, testo: str) -> None:
    percorso.write_text(f"#!/bin/sh\n{testo}\n")
    percorso.chmod(0o755)


class Refresh:
    def __init__(self, base: Path) -> None:
        self.clone, self.finti = base / "clone", base / "finti"
        self.disco, self.copia = base / "disco", base / "copia"
        self.registro = base / "registro"
        for cartella in (self.clone / "scripts", self.finti, self.disco, self.copia):
            cartella.mkdir(parents=True)
        for nome in ("refresh.sh", "stack.sh", "env.sh"):
            shutil.copy(_RADICE / "scripts" / nome, self.clone / "scripts")
        (self.clone / ".env").write_text(
            f"LIMEN_DISCO_DATI={self.disco}\nLIMEN_BACKUP_COPIA={self.copia}\n"
        )
        self.monta(True)
        _programma(self.finti / "docker", "echo true")
        self.pubblicazione("exit 0")
        self.limen()

    def monta(self, montato: bool) -> None:
        punto = self.disco if montato else Path("/")
        _programma(self.finti / "df", f'echo testata; echo "x 1 1 1 1% {punto}"')

    def pubblicazione(self, testo: str) -> None:
        _programma(
            self.clone / "scripts/pubblica_demo.sh",
            f'echo "pubblica $1" >>"{self.registro}"\n{testo}',
        )

    def limen(self, *, cycle: str = "echo '{}'", export: str = "", backup: str = "") -> None:
        copia = f"{self.disco}/limen/backup/backup/2026-12-26T09-30-00Z"
        backup = (
            backup
            or f'mkdir -p "{copia}"; cd "{copia}"; echo dump >limen.dump; echo {{}} >manifest.json'
        )
        _programma(
            self.finti / "limen",
            f'echo "$1" >>"{self.registro}"\n'
            f'case "$1" in cycle) {cycle};; export-demo) {export or ":"};; backup) {backup};; esac',
        )

    def lancia(self, *opzioni: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "scripts/refresh.sh", *opzioni],
            cwd=self.clone,
            env={
                "PATH": f"{self.finti}:/usr/bin:/bin:/usr/sbin:/sbin",
                "LIMEN_COMANDO": str(self.finti / "limen"),
            },
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    @property
    def passi(self) -> list[str]:
        return self.registro.read_text().split("\n")[:-1] if self.registro.exists() else []

    @property
    def fotografie(self) -> list[Path]:
        return sorted(p.parent for p in (self.disco / "limen/demo").glob("*/.limen-refresh"))


@pytest.fixture
def refresh(tmp_path: Path) -> Refresh:
    return Refresh(tmp_path)


def test_la_corsa_intera_e_la_seconda_dello_stesso_giorno(refresh: Refresh) -> None:
    esito = refresh.lancia()

    assert esito.returncode == 0, esito.stderr
    assert refresh.passi == ["cycle", "export-demo", "pubblica --si", "backup"]
    assert (refresh.copia / "2026-12-26T09-30-00Z/limen.dump").read_text() == "dump\n"

    di_nuovo = refresh.lancia()
    assert di_nuovo.returncode == 0
    assert "già" in di_nuovo.stdout
    assert len(refresh.passi) == 4
    assert refresh.lancia("--forza").returncode == 0
    assert len(refresh.passi) == 8


def test_senza_disco_non_parte_niente(refresh: Refresh) -> None:
    refresh.monta(False)

    esito = refresh.lancia()

    assert esito.returncode == 1
    assert "non è collegato" in esito.stderr
    assert refresh.passi == []
    assert not (refresh.disco / "limen").exists()


def test_dati_non_pronti_niente_pubblicazione(refresh: Refresh) -> None:
    refresh.limen(cycle="echo 'manca it-veneto'; exit 1")

    esito = refresh.lancia()

    assert esito.returncode == 1
    assert "it-veneto" in esito.stderr
    assert refresh.passi == ["cycle"]


@pytest.mark.parametrize(("errore", "tentativi"), [("FotografiaMossaError", 3), ("altro", 1)])
def test_la_fotografia_si_ritenta_solo_se_i_dati_si_sono_mossi(
    refresh: Refresh, errore: str, tentativi: int
) -> None:
    refresh.limen(export=f"echo {errore}; exit 1")

    assert refresh.lancia().returncode == 1
    assert refresh.passi == ["cycle", *["export-demo"] * tentativi]
    assert refresh.fotografie == []


def test_una_pubblicazione_fallita_non_segna_il_giorno(refresh: Refresh) -> None:
    refresh.pubblicazione("exit 1")
    assert refresh.lancia().returncode == 1
    assert "backup" not in refresh.passi

    refresh.pubblicazione("exit 0")
    assert refresh.lancia().returncode == 0


def test_il_backup_fallito_si_dice_ma_il_sito_e_aggiornato(refresh: Refresh) -> None:
    refresh.limen(backup="exit 1")

    esito = refresh.lancia()

    assert esito.returncode == 2
    assert "ATTENZIONE" in esito.stdout


def test_la_prova_non_pubblica(refresh: Refresh) -> None:
    assert refresh.lancia("--prova").returncode == 0
    assert refresh.passi == ["cycle", "export-demo", "pubblica --prova"]


def test_la_pulizia_tocca_solo_cio_che_ha_creato(refresh: Refresh) -> None:
    demo = refresh.disco / "limen/demo"
    for giorno in ("2026-12-20", "2026-12-21", "2026-12-22"):
        (demo / f"{giorno}-100000").mkdir(parents=True)
        (demo / f"{giorno}-100000/.limen-refresh").touch()
        (refresh.copia / f"{giorno}T09-30-00Z").mkdir()
    (demo / "2026-12-19").mkdir()
    (refresh.copia / "foto di famiglia").mkdir()

    assert refresh.lancia().returncode == 0

    assert len(refresh.fotografie) == 3
    assert not (demo / "2026-12-20-100000").exists()
    assert (demo / "2026-12-19").exists()
    assert sorted(p.name for p in refresh.copia.iterdir()) == [
        "2026-12-21T09-30-00Z",
        "2026-12-22T09-30-00Z",
        "2026-12-26T09-30-00Z",
        "foto di famiglia",
    ]


def test_una_corsa_per_volta(refresh: Refresh) -> None:
    lucchetto = refresh.disco / "limen/demo/.refresh.lock"
    lucchetto.mkdir(parents=True)
    vivo = subprocess.Popen(["sleep", "30"])
    try:
        (lucchetto / "pid").write_text(str(vivo.pid))
        assert "un'altra corsa" in refresh.lancia().stderr
        assert refresh.passi == []
    finally:
        vivo.kill()
        vivo.wait()
    assert refresh.lancia().returncode == 0
    assert not lucchetto.exists()


class Sito:
    """``gh`` e ``curl`` finti: il sito mostra la fotografia solo dopo l'Action."""

    def __init__(self, base: Path, *, online: datetime | None) -> None:
        self.dati, self.registro = base / "foto", base / "gh.log"
        self.nuova = datetime.now(UTC) - timedelta(hours=1)
        scrivi_dati(self.dati / "data", self.nuova)
        self.finti = base / "finti"
        self.finti.mkdir()
        manifest = base / "online.json"
        if online is not None:
            scrivi_dati(base / "vecchia", online)
            shutil.copy(base / "vecchia/manifest.json", manifest)
        _programma(self.finti / "curl", f'cat "{manifest}" 2>/dev/null || exit 22')
        _programma(
            self.finti / "gh",
            f'echo "$*" >>"{self.registro}"\n'
            'case "$*" in\n'
            '  "release view demo-data --json assets"*nuovo*) echo https://api/nuovo;;\n'
            '  "release view demo-data --json assets"*) echo https://api/vecchio;;\n'
            f'  "workflow run"*) cp "{self.dati}/data/manifest.json" "{manifest}";;\n'
            "esac",
        )

    def pubblica(self, *opzioni: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(_RADICE / "scripts/pubblica_demo.sh"), *opzioni, str(self.dati)],
            env={
                "PATH": f"{self.finti}:{Path(sys.executable).parent}:/usr/bin:/bin",
                "LIMEN_SITO_TENTATIVI": "2",
                "LIMEN_SITO_PASSO": "0",
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    @property
    def chiamate(self) -> list[str]:
        return self.registro.read_text().splitlines() if self.registro.exists() else []


def test_si_pubblica_e_verifica_il_sito(tmp_path: Path) -> None:
    sito = Sito(tmp_path, online=datetime.now(UTC) - timedelta(days=1))

    esito = sito.pubblica("--si")

    assert esito.returncode == 0, esito.stderr
    assert "online:" in esito.stdout
    carico, toglie, rinomina, avvia = (
        next(i for i, c in enumerate(sito.chiamate) if pezzo in c)
        for pezzo in ("release upload", "-X DELETE https://api/vecchio", "-X PATCH", "workflow run")
    )
    assert carico < toglie < rinomina < avvia


def test_un_caricamento_caduto_lascia_il_pacchetto_di_prima(tmp_path: Path) -> None:
    sito = Sito(tmp_path, online=None)
    gh = sito.finti / "gh"
    gh.write_text(
        gh.read_text().replace('case "$*" in\n', 'case "$*" in\n  "release upload"*) exit 1;;\n')
    )

    assert sito.pubblica("--si").returncode != 0
    assert not [c for c in sito.chiamate if "DELETE" in c or "workflow" in c]


def test_senza_si_e_senza_terminale_si_ferma(tmp_path: Path) -> None:
    sito = Sito(tmp_path, online=None)

    assert sito.pubblica().returncode == 1
    assert sito.chiamate == []


def test_una_fotografia_piu_vecchia_di_quella_online_si_rifiuta(tmp_path: Path) -> None:
    sito = Sito(tmp_path, online=datetime.now(UTC))

    esito = sito.pubblica("--si")

    assert esito.returncode == 1
    assert "più recente" in esito.stderr
    assert sito.chiamate == []


def test_se_il_sito_non_cambia_lo_dice(tmp_path: Path) -> None:
    sito = Sito(tmp_path, online=datetime.now(UTC) - timedelta(days=1))
    gh = sito.finti / "gh"
    gh.write_text(gh.read_text().replace("cp ", ": "))

    esito = sito.pubblica("--si")

    assert esito.returncode == 1
    assert "non mostra ancora" in esito.stderr
    assert json.loads((tmp_path / "foto/data/manifest.json").read_text())["istantanea"]
