"""``installa.sh`` su un Mac: Limen con una macchina Colima sua (#1070).

``docker``, ``colima``, ``brew``, ``uname`` e ``sysctl`` sono finti e registrano
come vengono chiamati: niente si installa e nessuna macchina parte.
"""

from __future__ import annotations

import os
import pty
import shutil
import subprocess
from pathlib import Path

import pytest

_RADICE = Path(__file__).resolve().parents[2]
_GB = 1024**3


class Mac:
    def __init__(self, base: Path) -> None:
        self.home = base
        self.clone = base / "clone"
        self.finti = base / "finti"
        self.registro = base / "registro"
        (self.clone / "scripts").mkdir(parents=True)
        self.finti.mkdir()
        for nome in ("installa.sh", "mac.sh", "stack.sh", "env.sh", "entro.sh"):
            shutil.copy(_RADICE / "scripts" / nome, self.clone / "scripts")
        shutil.copy(_RADICE / ".env.example", self.clone)
        seme = self.clone / "src/limen/data/seed"
        seme.mkdir(parents=True)
        (seme / "italy_regions_aoi.geojson").write_text('{"id":"it-puglia"}')
        self._scrivi(
            self.clone / "scripts" / "nuovo_host.sh", 'echo "PARTITO host=${DOCKER_HOST:-nessuno}"'
        )
        utente = ("-c", "user.name=t", "-c", "user.email=t@t")
        for comando in (["init", "-q"], [*utente, "commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(["git", *comando], cwd=self.clone, check=True)
        self.sistema("Darwin", "arm64")
        self.memoria(48)
        self.programma("colima")
        self.programma("brew", 'if [ "$1" = --prefix ]; then echo /brew; fi')
        self.docker(acceso=False)
        self.porte_occupate()

    def porte_occupate(self, *porte: int, limen: int | None = None) -> None:
        # curl esce con 7 se la connessione è rifiutata, con altro se qualcuno risponde;
        # con la CA di Limen esce con 0 solo dove risponde Limen.
        casi = "".join(f"*:{p}) exit 35;; " for p in porte)
        ca = f'case "$*" in *--cacert*:{limen}) exit 0;; *--cacert*) exit 60;; esac; '
        self._scrivi(
            self.finti / "curl", f'{ca}for u; do :; done; case "$u" in {casi}*) exit 7;; esac'
        )

    @staticmethod
    def _scrivi(percorso: Path, testo: str) -> None:
        percorso.write_text(f"#!/bin/sh\n{testo}\n")
        percorso.chmod(0o755)

    def programma(self, nome: str, testo: str = "") -> None:
        self._scrivi(self.finti / nome, f'echo "{nome} $*" >>"{self.registro}"\n{testo}')

    def sistema(self, nome: str, macchina: str) -> None:
        self._scrivi(
            self.finti / "uname", f'case "$1" in -m) echo {macchina};; *) echo {nome};; esac'
        )

    def memoria(self, gb: int) -> None:
        self._scrivi(
            self.finti / "sysctl", f'case "$2" in hw.memsize) echo {gb * _GB};; *) echo 10;; esac'
        )

    def docker(self, *, acceso: bool, manifesto: str = "exit 1", proxy: bool = False) -> None:
        # Il Docker di Limen (Colima) risponde sempre, quello di default solo se acceso.
        spento = "" if acceso else '[ -n "$DOCKER_HOST" ] || exit 1; '
        # Tante righe dopo la 443: chi smette di leggere appena la trova ferma docker a metà, e
        # con pipefail il sì diventava un no. Con una riga sola succedeva una volta ogni tanto.
        righe = "echo 443/tcp - 127.0.0.1:443; yes 80/tcp - 127.0.0.1:80 | head -n 50000"
        porte = righe if proxy else ":"
        self.programma(
            "docker",
            f'case "$1" in info) {spento}echo {16 * _GB};; manifest) {manifesto};; '
            f"port) {porte};; esac",
        )

    def togli(self, nome: str) -> None:
        (self.finti / nome).unlink()

    def lancia(
        self, *opzioni: str, risposte: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        # Il PATH di sistema, senza Homebrew: qui «manca colima» deve valere
        # anche su un Mac che ce l'ha.
        ambiente = {
            "PATH": f"{self.finti}:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(self.home),
            "LIMEN_MAC_PROVA": "1",
        }
        padrone = figlio = None
        if risposte is not None:
            padrone, figlio = pty.openpty()
            os.write(padrone, risposte.encode())
        try:
            return subprocess.run(
                ["bash", "scripts/installa.sh", *opzioni],
                cwd=self.clone,
                env=ambiente,
                stdin=subprocess.DEVNULL if figlio is None else figlio,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        finally:
            for fd in (padrone, figlio):
                if fd is not None:
                    os.close(fd)

    @property
    def chiamate(self) -> str:
        return self.registro.read_text() if self.registro.exists() else ""

    @property
    def env(self) -> dict[str, str]:
        righe = (self.clone / ".env").read_text().splitlines()
        return dict(r.split("=", 1) for r in righe if "=" in r and not r.startswith("#"))


@pytest.fixture
def mac(tmp_path: Path) -> Mac:
    return Mac(tmp_path)


def test_disco_interno_senza_docker(mac: Mac) -> None:
    esito = mac.lancia("--disco", "interno")
    assert esito.returncode == 0, esito.stderr
    radice = mac.home / "limen-data"
    socket = f"unix://{radice}/colima/limen/docker.sock"
    assert mac.env["LIMEN_DOCKER_HOST"] == socket
    assert mac.env["DATA_ROOT"] == f"{radice}/dati"
    assert "LIMEN_DISCO_DATI" not in mac.env
    assert f"PARTITO host={socket}" in esito.stdout
    avvio = next(r for r in mac.chiamate.splitlines() if r.startswith("colima start"))
    assert "--activate=false" in avvio
    assert f"--mount {radice}:w --mount {mac.home}/limen-backup:w" in avvio
    assert "brew" not in mac.chiamate


def test_disco_esterno(mac: Mac) -> None:
    # `df` finto: il disco è montato su se stesso, come un volume vero.
    disco = mac.home / "Disco"
    disco.mkdir()
    Mac._scrivi(mac.finti / "df", f'echo intestazione; echo "/dev/x 1 1 1 1% {disco}"')
    esito = mac.lancia("--disco", f"{disco}/")
    assert esito.returncode == 0, esito.stderr
    assert mac.env["LIMEN_DISCO_DATI"] == str(disco)
    assert mac.env["DATA_ROOT"] == f"{disco}/limen/dati"
    # Rilanciato senza opzioni ritrova la stessa macchina.
    mac.registro.unlink()
    prima = mac.env
    assert mac.lancia().returncode == 0
    assert mac.env == prima
    assert f"--mount {disco}/limen:w" in mac.chiamate


def test_le_credenziali_stanno_dove_docker_le_vede(mac: Mac) -> None:
    """Colima monta solo la cartella dei dati: un secret fuori ferma `core` all'avvio."""
    (mac.clone / "secrets").mkdir()
    (mac.clone / "secrets" / "cdse.json").write_text("{}")
    assert mac.lancia("--disco", "interno").returncode == 0
    copia = mac.home / "limen-data" / "secrets" / "cdse.json"
    assert mac.env["LIMEN_CDSE_SECRET_FILE"] == str(copia)
    assert copia.stat().st_mode & 0o777 == 0o600


def test_un_disco_non_montato_non_lascia_niente(mac: Mac) -> None:
    cartella = mac.home / "vuota"
    cartella.mkdir()
    esito = mac.lancia("--disco", str(cartella))
    assert esito.returncode != 0
    assert "non è un disco montato" in esito.stderr
    assert not (mac.clone / ".env").exists()
    assert list(cartella.iterdir()) == []
    assert "colima" not in mac.chiamate


def test_senza_docker_ne_terminale_dice_l_opzione(mac: Mac) -> None:
    esito = mac.lancia()
    assert esito.returncode != 0
    assert "--disco /Volumes/NOME" in esito.stderr
    assert "colima" not in mac.chiamate


def test_senza_docker_chiede(mac: Mac) -> None:
    no = mac.lancia(risposte="n\n")
    assert no.returncode != 0
    assert "colima" not in mac.chiamate
    si = mac.lancia(risposte="s\n\npuglia\n\n")
    assert si.returncode == 0, si.stderr
    assert "colima start" in mac.chiamate
    assert mac.env["INSTALLAZIONE__REGIONI"] == "puglia"


def test_un_docker_acceso_si_usa_come_prima(mac: Mac) -> None:
    mac.docker(acceso=True)
    esito = mac.lancia()
    assert esito.returncode == 0, esito.stderr
    assert "PARTITO host=nessuno" in esito.stdout
    assert "LIMEN_DOCKER_HOST" not in mac.env
    assert "colima" not in mac.chiamate


def test_colima_manca_si_installa_solo_dopo_un_si(mac: Mac) -> None:
    mac.togli("colima")
    esito = mac.lancia("--disco", "interno")
    assert esito.returncode != 0
    assert "brew install colima" in esito.stderr
    assert "brew" not in mac.chiamate
    installa = f'cp "{mac.finti}/docker" "{mac.finti}/colima"'
    mac.programma("brew", installa)
    esito = mac.lancia("--disco", "interno", risposte="s\n\npuglia\n\n")
    assert esito.returncode == 0, esito.stderr
    assert "brew install colima\n" in mac.chiamate


def test_senza_homebrew_si_ferma(mac: Mac) -> None:
    mac.togli("colima")
    mac.togli("brew")
    esito = mac.lancia("--disco", "interno", risposte="s\n")
    assert esito.returncode != 0
    assert "https://brew.sh" in esito.stderr
    assert not (mac.clone / ".env").exists()


@pytest.mark.parametrize(
    ("gb", "attesi", "avviso"), [(8, 8, True), (24, 12, False), (64, 20, False)]
)
def test_la_macchina_segue_la_memoria_del_mac(mac: Mac, gb: int, attesi: int, avviso: bool) -> None:
    mac.memoria(gb)
    esito = mac.lancia("--disco", "interno")
    assert esito.returncode == 0, esito.stderr
    assert f"--cpus 8 --memory {attesi} " in mac.chiamate
    assert ("non tutta Italia" in esito.stdout) is avviso


def test_dati_che_colima_non_vede(mac: Mac) -> None:
    (mac.clone / ".env").write_text("DATA_ROOT=/opt/limen\n")
    esito = mac.lancia("--disco", "interno")
    assert esito.returncode != 0
    assert "sposta i dati" in esito.stderr
    assert (mac.clone / ".env").read_text() == "DATA_ROOT=/opt/limen\n"


def test_immagini_pubblicate_per_arm64(mac: Mac) -> None:
    mac.docker(acceso=True, manifesto="""echo '"architecture": "amd64"'""")
    assert mac.lancia().returncode == 0
    assert "LIMEN_IMAGE_TAG" not in mac.env
    mac.docker(acceso=True, manifesto="""echo '"architecture": "arm64"'""")
    assert mac.lancia().returncode == 0
    assert mac.env["LIMEN_IMAGE_TAG"].startswith("sha-")


def test_su_linux_colima_non_c_entra(mac: Mac) -> None:
    mac.sistema("Linux", "x86_64")
    assert mac.lancia("--disco", "interno").returncode != 0
    mac.docker(acceso=True)
    esito = mac.lancia()
    assert esito.returncode == 0, esito.stderr
    assert "colima" not in mac.chiamate
    assert "LIMEN_DOCKER_HOST" not in mac.env


def test_rilanciato_con_il_disco_scollegato_non_crea_cartelle(mac: Mac) -> None:
    """Senza `--disco` il disco è quello del `.env`: la sua cartella resta vuota."""
    disco = mac.home / "disco"
    disco.mkdir()
    (mac.clone / ".env").write_text(
        f"LIMEN_DISCO_DATI={disco}\n"
        f"LIMEN_DOCKER_HOST=unix://{disco}/limen/colima/limen/docker.sock\n"
        f"DATA_ROOT={disco}/limen/dati\n"
    )
    esito = mac.lancia()
    assert esito.returncode != 0
    assert "non è montato" in esito.stderr
    assert list(disco.iterdir()) == []


def test_porte_libere_restano_quelle_di_sempre(mac: Mac) -> None:
    assert mac.lancia("--disco", "interno").returncode == 0
    assert "LIMEN_HTTPS_PORT" not in mac.env
    assert "LIMEN_HTTP_PORT" not in mac.env


def test_la_443_di_un_altro_programma_si_evita(mac: Mac) -> None:
    """Altrimenti l'indirizzo finale aprirebbe il sito dell'altro programma (#1066)."""
    mac.porte_occupate(80, 443, 8443)
    esito = mac.lancia("--disco", "interno")
    assert esito.returncode == 0, esito.stderr
    assert mac.env["LIMEN_HTTP_PORT"] == "8088"
    assert mac.env["LIMEN_HTTPS_PORT"] == "9443"
    # Rilanciato, la scelta resta anche se ora quella porta risponde.
    mac.porte_occupate(80, 443, 8443, 9443)
    assert mac.lancia("--disco", "interno").returncode == 0
    assert mac.env["LIMEN_HTTPS_PORT"] == "9443"


def test_tutte_le_porte_occupate_ferma_e_dice_come_fare(mac: Mac) -> None:
    mac.porte_occupate(80, 8088, 8888)
    esito = mac.lancia("--disco", "interno")
    assert esito.returncode != 0
    assert "LIMEN_HTTP_PORT" in esito.stderr
    assert "PARTITO" not in esito.stdout


def test_rilancio_con_limen_acceso_sulla_sua_porta(mac: Mac) -> None:
    mac.docker(acceso=False, proxy=True)
    mac.porte_occupate(80, 443, limen=443)
    assert mac.lancia("--disco", "interno").returncode == 0
    assert "LIMEN_HTTPS_PORT" not in mac.env


def test_limen_acceso_ma_sulla_443_risponde_un_altro(mac: Mac) -> None:
    """La macchina virtuale non si accorge del conflitto: il proxy è su e nessuno lo vede."""
    mac.docker(acceso=False, proxy=True)
    mac.porte_occupate(80, 443)
    assert mac.lancia("--disco", "interno").returncode == 0
    assert mac.env["LIMEN_HTTPS_PORT"] == "8443"


def test_un_dominio_vero_riporta_le_porte_di_sempre(mac: Mac) -> None:
    mac.porte_occupate(80, 443)
    assert mac.lancia("--disco", "interno").returncode == 0
    mac.porte_occupate()
    esito = mac.lancia("--disco", "interno", "--dominio", "limen.example.org")
    assert esito.returncode == 0, esito.stderr
    assert mac.env["LIMEN_HTTP_PORT"] == "80"
    assert mac.env["LIMEN_HTTPS_PORT"] == "443"


def test_dominio_localhost_resta_solo_su_questa_macchina(mac: Mac) -> None:
    assert mac.lancia("--disco", "interno", "--dominio", "localhost").returncode == 0
    assert mac.env["LIMEN_PROXY_BIND"] == "127.0.0.1"


def test_verso_un_dominio_la_443_di_un_altro_si_dice(mac: Mac) -> None:
    mac.porte_occupate(443)
    esito = mac.lancia("--disco", "interno", "--dominio", "limen.example.org")
    assert esito.returncode == 0, esito.stderr
    assert "la porta 443 è già usata" in esito.stdout + esito.stderr
