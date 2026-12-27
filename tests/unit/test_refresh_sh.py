"""L'aggiornamento quotidiano: ``scripts/refresh.sh`` e la pubblicazione senza domande.

``docker``, ``gh``, ``curl`` e ``limen`` sono finti: niente esce dalla macchina.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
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
        for nome in ("refresh.sh", "stack.sh", "env.sh", "entro.sh"):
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
                "LIMEN_FOTO_PAUSA": "0",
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
    assert refresh.passi == ["backup", "cycle", "export-demo", "pubblica --si"]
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
    assert refresh.passi == ["backup", "cycle"]


@pytest.mark.parametrize(("errore", "tentativi"), [("FotografiaMossaError", 6), ("altro", 1)])
def test_la_fotografia_si_ritenta_solo_se_i_dati_si_sono_mossi(
    refresh: Refresh, errore: str, tentativi: int
) -> None:
    refresh.limen(export=f"echo {errore}; exit 1")

    assert refresh.lancia().returncode == 1
    assert refresh.passi == ["backup", *["cycle", "export-demo"] * tentativi]
    assert refresh.fotografie == []


def test_se_i_dati_nuovi_non_sono_pronti_la_fotografia_a_meta_sparisce(refresh: Refresh) -> None:
    refresh.limen(
        cycle=f'[ "$(grep -c cycle "{refresh.registro}")" = 1 ] || exit 1',
        export="echo FotografiaMossaError; exit 1",
    )

    assert refresh.lancia().returncode == 1
    assert refresh.passi == ["backup", "cycle", "export-demo", "cycle"]
    assert refresh.fotografie == []


def test_una_pubblicazione_fallita_si_ritenta_senza_rifare_il_backup(refresh: Refresh) -> None:
    refresh.pubblicazione("exit 1")
    assert refresh.lancia().returncode == 1

    refresh.pubblicazione("exit 0")
    assert refresh.lancia().returncode == 0
    assert refresh.passi.count("backup") == 1


def test_il_backup_fallito_si_ritenta_senza_ripubblicare(refresh: Refresh) -> None:
    refresh.limen(backup="exit 1")

    esito = refresh.lancia()

    assert esito.returncode == 2
    assert "ATTENZIONE" in esito.stdout
    refresh.limen()
    assert refresh.lancia().returncode == 0
    assert refresh.passi == ["backup", "cycle", "export-demo", "pubblica --si", "backup"]


def test_una_copia_impossibile_non_passa_per_fatta(refresh: Refresh) -> None:
    refresh.limen(backup="exit 0")
    assert refresh.lancia().returncode == 2

    refresh.limen()
    refresh.copia.rmdir()
    assert refresh.lancia().returncode == 2


def test_la_prova_non_pubblica(refresh: Refresh) -> None:
    assert refresh.lancia("--prova").returncode == 0
    assert refresh.passi == ["cycle", "export-demo", "pubblica --prova"]


def test_i_soli_dati_non_fotografano_e_non_segnano_la_giornata(refresh: Refresh) -> None:
    assert refresh.lancia("--dati").returncode == 0
    assert refresh.passi == ["cycle"]
    assert refresh.fotografie == []

    assert refresh.lancia().returncode == 0
    assert refresh.passi == ["cycle", "backup", "cycle", "export-demo", "pubblica --si"]
    assert refresh.lancia("--dati").returncode == 0
    assert refresh.passi[-1] == "cycle"
    assert refresh.lancia("--dati", "--prova").returncode == 64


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


def test_il_lucchetto_di_un_altro_programma_non_ferma(refresh: Refresh) -> None:
    lucchetto = refresh.disco / "limen/demo/.refresh.lock"
    lucchetto.mkdir(parents=True)
    vivo = subprocess.Popen(["sleep", "30"])
    try:
        (lucchetto / "pid").write_text(str(vivo.pid))
        assert refresh.lancia().returncode == 0
    finally:
        vivo.kill()
        vivo.wait()


def test_una_corsa_per_volta(refresh: Refresh) -> None:
    lucchetto = refresh.disco / "limen/demo/.refresh.lock"
    lucchetto.mkdir(parents=True)
    vivo = subprocess.Popen(["bash", "-c", "sleep 30; :", "refresh.sh"])
    try:
        (lucchetto / "pid").write_text(str(vivo.pid))
        assert "un'altra corsa" in refresh.lancia().stderr
        assert refresh.passi == []
    finally:
        vivo.kill()
        vivo.wait()
    assert refresh.lancia().returncode == 0
    assert not lucchetto.exists()


def _container(
    refresh: Refresh, *opzioni: str, demo: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Il modo del container MCP: niente .env, niente stack.sh, `limen` nel PATH."""
    (refresh.clone / ".env").unlink(missing_ok=True)
    (refresh.clone / "scripts/stack.sh").unlink(missing_ok=True)
    for nome in ("docker", "gh", "df"):
        _programma(refresh.finti / nome, f'echo {nome} >>"{refresh.registro}"')
    return subprocess.run(
        ["bash", "scripts/refresh.sh", *opzioni],
        cwd=refresh.clone,
        env={
            "PATH": f"{refresh.finti}:{Path(sys.executable).parent}:/usr/bin:/bin",
            "LIMEN_NEL_CONTAINER": "1",
            "LIMEN_DEMO_DIR": str(demo or refresh.disco / "limen/demo"),
            "LIMEN_FOTO_PAUSA": "0",
            "OPENMETEO__INSTANCE_URL": "http://openmeteo:8080",
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_nel_container_solo_dati_e_prova(refresh: Refresh) -> None:
    visto = refresh.registro.parent / "ambiente"
    demo = refresh.disco / "limen/demo"
    refresh.limen(
        cycle=f'echo "$OPENMETEO__INSTANCE_URL $DB__COMMAND_TIMEOUT_SECONDS" >"{visto}"; '
        f'cat "{demo}/.refresh.lock/dove" >>"{visto}"; '
        f'ls "{demo}/.refresh.lock" >>"{visto}"'
    )

    dati = _container(refresh, "--dati")
    assert dati.returncode == 0, dati.stderr
    assert visto.read_text().split() == [
        "http://openmeteo:8080", "120", "container", "battito", "dove", "pid",
    ]  # fmt: skip

    prova = _container(refresh, "--prova")
    assert prova.returncode == 0, prova.stderr
    assert refresh.passi == ["cycle", "cycle", "export-demo", "pubblica --prova"]
    assert (refresh.fotografie[0] / ".pronta").is_file()
    assert list((demo / "log").glob("refresh-*.log"))
    assert not (demo / ".refresh.lock").exists()


@pytest.mark.parametrize("opzioni", [(), ("--forza",), ("--pubblica",)])
def test_nel_container_gli_altri_modi_si_rifiutano(
    refresh: Refresh, opzioni: tuple[str, ...]
) -> None:
    assert _container(refresh, *opzioni).returncode == 64
    assert refresh.passi == []


def test_una_cartella_non_scrivibile_si_dice(refresh: Refresh) -> None:
    chiusa = refresh.disco / "chiusa"
    chiusa.mkdir(mode=0o500)

    esito = _container(refresh, "--dati", demo=chiusa)

    assert esito.returncode == 1
    assert "FERMO" in esito.stderr
    assert refresh.passi == []


def _lucchetto(refresh: Refresh, dove: str, pid: int, minuti: int) -> Path:
    lucchetto = refresh.disco / "limen/demo/.refresh.lock"
    lucchetto.mkdir(parents=True)
    (lucchetto / "dove").write_text(dove)
    (lucchetto / "pid").write_text(str(pid))
    (lucchetto / "battito").touch()
    quando = time.time() - minuti * 60
    for percorso in (lucchetto / "battito", lucchetto):
        os.utime(percorso, (quando, quando))
    return lucchetto


@pytest.mark.parametrize(("minuti", "fermo"), [(1, True), (10, False)])
@pytest.mark.parametrize("altrove", ["host", "container"])
def test_il_lucchetto_dell_altro_lato_vale_finche_batte(
    refresh: Refresh, altrove: str, minuti: int, fermo: bool
) -> None:
    lucchetto = _lucchetto(refresh, altrove, 999999, minuti)

    esito = _container(refresh, "--dati") if altrove == "host" else refresh.lancia("--dati")

    assert (esito.returncode == 1) is fermo, esito.stderr
    assert ("un'altra corsa" in esito.stderr) is fermo
    assert lucchetto.exists() is fermo
    assert ("cycle" in refresh.passi) is not fermo


def test_nel_container_il_lucchetto_di_un_processo_morto_non_blocca(refresh: Refresh) -> None:
    vivo = subprocess.Popen(["bash", "-c", "sleep 30; :", "refresh.sh"])
    try:
        _lucchetto(refresh, "container", vivo.pid, 60)
        assert "un'altra corsa" in _container(refresh, "--dati").stderr
    finally:
        vivo.kill()
        vivo.wait()

    assert _container(refresh, "--dati").returncode == 0
    assert refresh.passi == ["cycle"]


def test_una_fotografia_bocciata_non_e_pronta(refresh: Refresh) -> None:
    refresh.pubblicazione("exit 1")

    assert refresh.lancia("--prova").returncode == 1
    assert not (refresh.fotografie[0] / ".pronta").exists()


def test_la_corsa_intera_segna_la_fotografia(refresh: Refresh) -> None:
    assert refresh.lancia().returncode == 0
    assert (refresh.fotografie[0] / ".pronta").is_file()


def test_pubblica_sceglie_l_ultima_fotografia_pronta(refresh: Refresh) -> None:
    demo = refresh.disco / "limen/demo"
    for nome in ("2026-12-20-100000", "2026-12-21-100000", "2026-12-22-100000"):
        (demo / nome).mkdir(parents=True)
    (demo / "2026-12-20-100000/.pronta").touch()
    (demo / "2026-12-21-100000/.pronta").touch()
    refresh.pubblicazione(f'echo "$2" >>"{refresh.registro}"')

    esito = refresh.lancia("--pubblica")

    assert esito.returncode == 0, esito.stderr
    assert refresh.passi == ["pubblica --si", str(demo / "2026-12-21-100000")]
    # Non è di oggi: la corsa quotidiana deve ancora pubblicare la sua.
    assert not (demo / ".ultima-pubblicazione").exists()
    assert not (demo / ".ultimo-backup").exists()
    assert not (demo / ".refresh.lock").exists()


def test_pubblica_una_fotografia_di_oggi_vale_per_la_giornata(refresh: Refresh) -> None:
    demo = refresh.disco / "limen/demo"
    di_oggi = demo / f"{datetime.now(UTC):%Y-%m-%d}-000000-abcd"
    di_oggi.mkdir(parents=True)
    (di_oggi / ".limen-refresh").touch()
    (di_oggi / ".pronta").touch()
    refresh.pubblicazione("exit 0")

    assert refresh.lancia("--pubblica").returncode == 0
    assert (demo / ".ultima-pubblicazione").read_text().strip()


def test_pubblica_senza_fotografie_pronte_o_fallita(refresh: Refresh) -> None:
    demo = refresh.disco / "limen/demo"
    (demo / "2026-12-22-100000").mkdir(parents=True)

    assert refresh.lancia("--pubblica").returncode == 1
    assert refresh.passi == []

    (demo / "2026-12-22-100000/.pronta").touch()
    refresh.pubblicazione("exit 1")
    assert refresh.lancia("--pubblica").returncode == 1
    assert not (demo / ".ultima-pubblicazione").exists()
    assert refresh.lancia("--pubblica", "--prova").returncode == 64
    assert refresh.lancia("--pubblica", "--dati").returncode == 64


def test_la_prova_gira_con_i_soli_file_dell_immagine(refresh: Refresh, tmp_path: Path) -> None:
    dockerfile = (_RADICE / "infra/docker/Dockerfile.api").read_text(encoding="utf-8")
    nell_immagine = {
        nome
        for riga in dockerfile.splitlines()
        if riga.startswith("COPY scripts/")
        for nome in re.findall(r"scripts/([a-z_]+\.(?:sh|py))", riga)
    }
    shutil.rmtree(refresh.clone / "scripts")
    (refresh.clone / "scripts").mkdir()
    for nome in nell_immagine:
        shutil.copy(_RADICE / "scripts" / nome, refresh.clone / "scripts")
    scrivi_dati(tmp_path / "esportata", datetime.now(UTC))
    refresh.limen(export=f'mkdir -p "$3/data" && cp -R "{tmp_path}/esportata/." "$3/data"')
    _programma(refresh.finti / "curl", f'echo curl >>"{refresh.registro}"; exit 127')

    esito = _container(refresh, "--prova")

    assert esito.returncode == 0, esito.stdout + esito.stderr
    assert refresh.passi == ["cycle", "export-demo"]
    assert (refresh.fotografie[0] / ".pronta").is_file()


def test_lo_stack_dice_al_compose_dove_stanno_le_fotografie(refresh: Refresh) -> None:
    esito = subprocess.run(
        ["bash", "-c", '. scripts/stack.sh; echo "$LIMEN_FOTO_DIR"'],
        cwd=refresh.clone,
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )

    assert esito.stdout.strip() == f"{refresh.disco}/limen/demo"


_GH = """#!/usr/bin/env python3
import json, pathlib, re, shutil, sys
base = pathlib.Path(sys.argv[0]).parent.parent
args, riga = sys.argv[1:], " ".join(sys.argv[1:])
(base / "gh.log").open("a").write(riga + "\\n")
stato = base / "release.json"
a = json.loads(stato.read_text())
cade = (base / "cade").read_text() if (base / "cade").exists() else None
if cade and cade in riga:
    sys.exit(1)
if "--json assets" in riga:
    nome = re.search(r'name == "([^"]+)"', riga)[1]
    print("\\n".join(f"https://api/{i}" for i, n in a.items() if n == nome))
elif args[:2] == ["release", "upload"]:
    nome = pathlib.Path(args[3]).name
    a = {i: n for i, n in a.items() if n != nome} | {str(len(riga) + len(a)): nome}
elif "DELETE" in args:
    del a[args[-1].rsplit("/", 1)[1]]
elif "PATCH" in args:
    nuovo = args[args.index("-f") + 1].removeprefix("name=")
    assert nuovo not in a.values(), "nome occupato"
    a[args[3].rsplit("/", 1)[1]] = nuovo
elif args[:2] == ["workflow", "run"]:
    shutil.copy(base / "foto/data/manifest.json", base / "online.json")
stato.write_text(json.dumps(a))
"""


class Sito:
    """``gh`` e ``curl`` finti: il sito mostra la fotografia solo dopo l'Action."""

    def __init__(self, base: Path, *, online: datetime | None, ore: int = 1) -> None:
        self.base, self.dati, self.registro = base, base / "foto", base / "gh.log"
        scrivi_dati(self.dati / "data", datetime.now(UTC) - timedelta(hours=ore))
        self.finti = base / "finti"
        self.finti.mkdir()
        manifest = base / "online.json"
        if online is not None:
            scrivi_dati(base / "vecchia", online)
            shutil.copy(base / "vecchia/manifest.json", manifest)
        _programma(self.finti / "curl", f'cat "{manifest}" 2>/dev/null || exit 22')
        (self.finti / "gh").write_text(_GH)
        (self.finti / "gh").chmod(0o755)
        self.allegati({"1": "demo-data.tar.gz"})

    def allegati(self, elenco: dict[str, str]) -> None:
        (self.base / "release.json").write_text(json.dumps(elenco))

    @property
    def sulla_release(self) -> list[str]:
        return sorted(json.loads((self.base / "release.json").read_text()).values())

    def cade(self, pezzo: str) -> None:
        (self.base / "cade").write_text(pezzo)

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
    assert sito.sulla_release == ["demo-data.tar.gz"]
    assert "1" not in json.loads((tmp_path / "release.json").read_text())


@pytest.mark.parametrize(
    "pezzo",
    ["release upload", "name=demo-data-vecchio", "name=demo-data.tar.gz", "DELETE", "workflow"],
)
def test_se_cade_a_meta_resta_sempre_un_pacchetto_e_si_riprende(tmp_path: Path, pezzo: str) -> None:
    sito = Sito(tmp_path, online=None)
    sito.cade(pezzo)
    assert sito.pubblica("--si").returncode != 0
    assert sito.sulla_release

    # E se alla corsa dopo cade anche il caricamento, un pacchetto intero c'è.
    sito.cade("release upload")
    assert sito.pubblica("--si").returncode != 0
    assert "demo-data.tar.gz" in sito.sulla_release

    (tmp_path / "cade").unlink()
    assert sito.pubblica("--si").returncode == 0
    assert sito.sulla_release == ["demo-data.tar.gz"]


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


def test_la_fotografia_gia_online_e_un_successo(tmp_path: Path) -> None:
    sito = Sito(tmp_path, online=None)
    shutil.copy(tmp_path / "foto/data/manifest.json", tmp_path / "online.json")

    assert sito.pubblica("--si").returncode == 0
    assert sito.chiamate == []


def test_una_seconda_fotografia_della_stessa_mattina_si_pubblica(tmp_path: Path) -> None:
    sito = Sito(tmp_path, online=None)
    prima = json.loads((tmp_path / "foto/data/manifest.json").read_text())
    prima["generato"] = "2026-01-01T00:00:00+00:00"
    (tmp_path / "online.json").write_text(json.dumps(prima))

    assert sito.pubblica("--si").returncode == 0
    assert any("workflow run" in c for c in sito.chiamate)


def _entro(secondi: int, *comando: str) -> tuple[int, str, float]:
    inizio = time.monotonic()
    esito = subprocess.run(
        ["bash", "-c", f'. "{_RADICE}/scripts/entro.sh"; x=$(entro {secondi} "$@"); c=$?;'
         ' echo "$x"; exit $c', "_", *comando],
        capture_output=True, text=True, timeout=30, check=False,
    )  # fmt: skip
    return esito.returncode, esito.stdout.strip(), time.monotonic() - inizio


def test_entro_ferma_anche_chi_ignora_i_segnali_e_i_suoi_figli() -> None:
    codice, _, durata = _entro(1, "sh", "-c", "trap '' ALRM TERM; sleep 25 & sleep 25; sleep 25")

    assert codice == 124
    assert durata < 15


def test_entro_lascia_passare_uscita_e_testo() -> None:
    assert _entro(20, "sh", "-c", "echo fatto; exit 3")[:2] == (3, "fatto")


def test_da_solo_non_pubblica_dati_di_ieri(tmp_path: Path) -> None:
    sito = Sito(tmp_path, online=None, ore=30)

    esito = sito.pubblica("--si")

    assert esito.returncode == 1
    assert "24 ore" in esito.stderr
    assert sito.chiamate == []


def test_se_il_sito_non_cambia_lo_dice(tmp_path: Path) -> None:
    sito = Sito(tmp_path, online=datetime.now(UTC) - timedelta(days=1))
    gh = sito.finti / "gh"
    gh.write_text(gh.read_text().replace('base / "online.json"', 'base / "altrove.json"'))

    esito = sito.pubblica("--si")

    assert esito.returncode == 1
    assert "non mostra ancora" in esito.stderr
