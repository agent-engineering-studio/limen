"""Con i dati su un disco esterno lo stack parte solo se il disco c'è (#1070).

Un disco scollegato lascia a volte la sua cartella vuota in ``/Volumes``: senza
il controllo Limen ci scriverebbe dentro, cioè sul disco interno. ``docker`` e
``colima`` sono finti e registrano come vengono chiamati.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_RADICE = Path(__file__).resolve().parents[2]
_SOCKET = "unix:///dove/sta/colima/docker.sock"


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    dove = tmp_path / "clone"
    (dove / "infra").mkdir(parents=True)
    shutil.copytree(_RADICE / "scripts", dove / "scripts")
    shutil.copytree(_RADICE / "infra" / "docker", dove / "infra" / "docker")
    finti = tmp_path / "finti"
    finti.mkdir()
    for nome in ("docker", "colima"):
        eseguibile = finti / nome
        eseguibile.write_text(
            f'#!/bin/sh\necho "{nome} host=${{DOCKER_HOST:-nessuno}} $*" >>"$REGISTRO"\n'
        )
        eseguibile.chmod(0o755)
    # `mac.sh` misura il Mac: su Linux queste chiavi non ci sono.
    sysctl = finti / "sysctl"
    sysctl.write_text(
        '#!/bin/sh\ncase "$2" in hw.ncpu) echo 14 ;; hw.memsize) echo 51539607552 ;; esac\n'
    )
    sysctl.chmod(0o755)
    return dove


def _lancia(
    clone: Path, env_file: str, *comando: str, **ambiente: str
) -> tuple[subprocess.CompletedProcess[str], str]:
    (clone / ".env").write_text(env_file)
    registro = clone.parent / "registro"
    registro.write_text("")
    esito = subprocess.run(
        ["bash", *comando],
        cwd=clone,
        env={
            "PATH": f"{clone.parent / 'finti'}:{os.environ['PATH']}",
            "HOME": str(clone.parent),
            "REGISTRO": str(registro),
            **ambiente,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return esito, registro.read_text()


@pytest.mark.parametrize("comando", ["up", "build", "db", "compose"])
def test_disco_assente_ferma_lo_stack(clone: Path, comando: str) -> None:
    env = f"LIMEN_DISCO_DATI={clone.parent}/assente\nDB__TILES_PASSWORD={'a' * 48}\n"
    esito, chiamate = _lancia(clone, env, "scripts/stack.sh", comando)
    assert esito.returncode != 0
    assert "non è montato" in esito.stderr
    assert chiamate == ""


def test_cartella_vuota_al_posto_del_disco(clone: Path) -> None:
    disco = clone.parent / "Volumi con spazio"
    disco.mkdir()
    env = f"LIMEN_DISCO_DATI={disco}\nDATA_ROOT={disco}/dati\n"
    esito, chiamate = _lancia(clone, env, "scripts/stack.sh", "build")
    assert esito.returncode != 0
    assert chiamate == ""
    assert list(disco.iterdir()) == []


def test_disco_montato_parte(clone: Path) -> None:
    esito, chiamate = _lancia(clone, "LIMEN_DISCO_DATI=/\n", "scripts/stack.sh", "compose", "ps")
    assert esito.returncode == 0, esito.stderr
    assert chiamate.startswith("docker ")


def test_senza_variabili_come_prima(clone: Path) -> None:
    esito, chiamate = _lancia(clone, "", "scripts/stack.sh", "compose", "ps")
    assert esito.returncode == 0, esito.stderr
    assert "host=nessuno" in chiamate
    _, con_ambiente = _lancia(
        clone, "", "scripts/stack.sh", "compose", "ps", DOCKER_HOST="unix:///mio.sock"
    )
    assert "host=unix:///mio.sock" in con_ambiente


def test_docker_host_dal_env(clone: Path) -> None:
    _, chiamate = _lancia(
        clone,
        f"LIMEN_DOCKER_HOST={_SOCKET}\n",
        "scripts/stack.sh",
        "compose",
        "ps",
        DOCKER_HOST="unix:///altro.sock",
    )
    assert f"host={_SOCKET}" in chiamate


def test_spegnere_si_puo_sempre(clone: Path) -> None:
    env = f"LIMEN_DISCO_DATI={clone.parent}/assente\n"
    esito, chiamate = _lancia(clone, env, "scripts/stack.sh", "down")
    assert esito.returncode == 0, esito.stderr
    assert " down" in chiamate


def test_load_static_data_si_ferma(clone: Path) -> None:
    disco = clone.parent / "disco"
    disco.mkdir()
    env = f"LIMEN_DISCO_DATI={disco}\nDATA_ROOT={disco}/dati\n"
    esito, chiamate = _lancia(
        clone, env, "scripts/load_static_data.sh", LIMEN_STATICI="docker", UV="uv-finto"
    )
    assert esito.returncode != 0
    assert chiamate == ""
    assert list(disco.iterdir()) == []


@pytest.mark.parametrize(
    ("righe", "atteso"),
    [
        ("OPENMETEO__PROFILE=autonomous\n", "http://127.0.0.1:8085"),
        (
            "OPENMETEO__PROFILE=autonomous\nOPENMETEO__INSTANCE_URL=http://openmeteo:8080\n",
            "http://127.0.0.1:8085",
        ),
        (
            "OPENMETEO__PROFILE=autonomous\nOPENMETEO__INSTANCE_URL=http://meteo.lan:9000\n",
            "http://meteo.lan:9000",
        ),
        (
            "OPENMETEO__PROFILE=autonomous\nLIMEN_OPENMETEO_BIND=192.168.1.5\n",
            "http://192.168.1.5:8085",
        ),
        ("", "nessuno"),
    ],
)
def test_sull_host_l_istanza_meteo_ha_un_indirizzo_raggiungibile(
    clone: Path, righe: str, atteso: str
) -> None:
    """`openmeteo` esiste solo nella rete di Docker: 18 regioni senza riferimento della pioggia."""
    uv = clone.parent / "finti" / "uv"
    uv.write_text('#!/bin/sh\necho "$3 ${OPENMETEO__INSTANCE_URL:-nessuno}" >>"$REGISTRO"\n')
    uv.chmod(0o755)
    esito, chiamate = _lancia(
        clone,
        f"DATA_ROOT={clone.parent}/dati\n{righe}",
        "scripts/load_static_data.sh",
        LIMEN_STATICI="host",
        LIMEN_STATICI_SCARICA="0",
    )
    assert esito.returncode == 0, esito.stderr
    assert f"bootstrap-static {atteso}" in chiamate.splitlines()


def test_nel_container_l_istanza_meteo_resta_quella_di_docker(clone: Path) -> None:
    limen = clone.parent / "finti" / "limen"
    limen.write_text('#!/bin/sh\necho "$1 ${OPENMETEO__INSTANCE_URL:-nessuno}" >>"$REGISTRO"\n')
    limen.chmod(0o755)
    esito, chiamate = _lancia(
        clone,
        f"DATA_ROOT={clone.parent}/dati\nOPENMETEO__PROFILE=autonomous\n",
        "scripts/load_static_data.sh",
        LIMEN_STATICI="qui",
        LIMEN_STATICI_SCARICA="0",
    )
    assert esito.returncode == 0, esito.stderr
    assert "bootstrap-static nessuno" in chiamate.splitlines()


def test_mac_non_cambia_contesto(clone: Path) -> None:
    esito, chiamate = _lancia(
        clone, "LIMEN_DISCO_DATI=/\n", "scripts/mac.sh", "macchina", LIMEN_MAC_PROVA="1"
    )
    assert esito.returncode == 0, esito.stderr
    avvio = next(r for r in chiamate.splitlines() if r.startswith("colima") and " start " in r)
    assert "--activate=false" in avvio
    assert "--ssh-config=false" in avvio
    assert "--mount /limen:w" in avvio


def test_mac_si_ferma_senza_disco(clone: Path) -> None:
    esito, chiamate = _lancia(
        clone,
        f"LIMEN_DISCO_DATI={clone.parent}/assente\n",
        "scripts/mac.sh",
        "avvia",
        LIMEN_MAC_PROVA="1",
    )
    assert esito.returncode != 0
    assert chiamate == ""


def _mac(clone: Path, extra: str = "") -> tuple[subprocess.CompletedProcess[str], str]:
    env = "LIMEN_DISCO_DATI=/\nLIMEN_DOCKER_HOST=unix:///limen/colima/limen/docker.sock\n" + extra
    return _lancia(clone, env, "scripts/mac.sh", "avvia", LIMEN_MAC_PROVA="1")


def test_mac_accende_anche_la_mappa_e_il_server_per_claude(clone: Path) -> None:
    esito, chiamate = _mac(clone)
    assert esito.returncode == 0, esito.stderr
    calcoli, vista = (r for r in chiamate.splitlines() if " up -d" in r)
    assert calcoli.endswith("core api pg_tileserv")
    assert vista.endswith("--wait-timeout 120 frontend-static mcp")
    assert "--profile frontend-static" in vista
    assert "http://localhost:5173" in esito.stdout


def test_mac_accende_il_laboratorio_solo_se_chiesto(clone: Path) -> None:
    for valore, atteso in (("0", "pg_tileserv"), ("1", "pg_tileserv lab")):
        esito, chiamate = _mac(clone, f"LIMEN_LAB={valore}\n")
        assert esito.returncode == 0, esito.stderr
        calcoli = next(r for r in chiamate.splitlines() if " up -d" in r)
        assert calcoli.endswith(atteso)


def test_mac_con_un_dominio_accende_anche_il_proxy(clone: Path) -> None:
    esito, chiamate = _mac(clone, "LIMEN_DOMINIO=localhost\n")
    accesi = [r for r in chiamate.splitlines() if " up -d" in r]
    assert accesi[-1].endswith("frontend-static mcp proxy")
    assert chiamate.splitlines()[-1].endswith("restart pg_tileserv")
    assert "https://localhost" in esito.stdout


@pytest.mark.parametrize(
    ("copie", "montate"), [("/limen/backup", False), ("/limen-backup", True), ("", False)]
)
def test_i_backup_dentro_limen_non_si_montano_due_volte(
    clone: Path, copie: str, montate: bool
) -> None:
    """Colima si ferma su due montaggi sovrapposti (#1066)."""
    esito, chiamate = _mac(clone, f"LIMEN_BACKUP_DIR={copie}\n")
    assert esito.returncode == 0, esito.stderr
    avvio = next(r for r in chiamate.splitlines() if " start limen" in r)
    assert avvio.count("--mount ") == (2 if montate else 1)


@pytest.mark.parametrize("comando", ["up", "down"])
def test_sul_mac_il_server_per_claude_segue_lo_stack(clone: Path, comando: str) -> None:
    """Compose ignora i servizi dei profili spenti: `down` lascerebbe acceso `limen-mcp`."""
    env = "LIMEN_DISCO_DATI=/\nLIMEN_DOCKER_HOST=unix:///limen/colima/limen/docker.sock\n"
    env += f"DB__TILES_PASSWORD={'a' * 32}\n"
    _, chiamate = _lancia(clone, env, "scripts/stack.sh", comando)
    assert "--profile agenti" in chiamate
    # Su Linux parte con lo stack, e si spegne con una riga.
    linux = f"DB__TILES_PASSWORD={'a' * 32}\nDATA_ROOT={clone.parent}/dati\n"
    _, chiamate = _lancia(clone, linux, "scripts/stack.sh", comando)
    assert "--profile agenti" in chiamate
    _, chiamate = _lancia(clone, linux + "LIMEN_AGENTI=0\n", "scripts/stack.sh", comando)
    assert chiamate
    assert "--profile agenti" not in chiamate


def test_mac_dice_la_porta_scelta_dall_installazione(clone: Path) -> None:
    esito, _ = _mac(clone, "LIMEN_DOMINIO=localhost\nLIMEN_HTTPS_PORT=8443\n")
    assert "https://localhost:8443" in esito.stdout


def test_mac_la_mappa_rotta_non_ferma_i_calcoli(clone: Path) -> None:
    docker = clone.parent / "finti" / "docker"
    docker.write_text(docker.read_text() + 'case "$*" in *frontend-static\\ mcp) exit 1 ;; esac\n')
    esito, chiamate = _mac(clone)
    assert esito.returncode == 0
    assert "core api pg_tileserv" in chiamate
    assert "non sono partiti" in esito.stderr


def test_build_non_scarica_le_immagini_appena_costruite(clone: Path) -> None:
    """`lab` e `lab-api` usano `limen/api` senza `build:`: su Docker Hub non c'è."""
    esito, chiamate = _lancia(clone, "", "scripts/stack.sh", "build")
    assert esito.returncode == 0, esito.stderr
    scarico = next(r for r in chiamate.splitlines() if " pull " in r)
    assert "--policy missing" in scarico


def test_gli_script_sono_eseguibili() -> None:
    """`init_data.sh` e `nuovo_host.sh` li chiamano per percorso, senza `bash`."""
    senza = [p.name for p in (_RADICE / "scripts").glob("*.sh") if not os.access(p, os.X_OK)]
    assert senza == []


def test_init_data_carica_anche_i_comuni(clone: Path) -> None:
    """Senza `seed-municipalities` non c'è allerta per comune: dopo i confini ISTAT."""
    for percorso in (clone.parent / "finti" / "uv", clone / "scripts" / "load_static_data.sh"):
        percorso.write_text('#!/bin/sh\necho "$(basename "$0") $*" >>"$REGISTRO"\n')
        percorso.chmod(0o755)
    esito, chiamate = _lancia(clone, "", "scripts/init_data.sh")
    assert esito.returncode == 0, esito.stderr
    passi = [r.removeprefix("uv run limen ").strip() for r in chiamate.splitlines()]
    assert passi[-3:] == ["load_static_data.sh", "seed-municipalities", "calibrate"]


def test_nuovo_host_non_crea_cartelle_senza_disco(clone: Path) -> None:
    disco = clone.parent / "disco"
    disco.mkdir()
    env = f"LIMEN_DISCO_DATI={disco}\nDATA_ROOT={disco}/dati\n"
    esito, chiamate = _lancia(clone, env, "scripts/nuovo_host.sh", "--solo-stack")
    assert esito.returncode != 0
    assert "non è montato" in esito.stderr
    assert chiamate == ""
    assert list(disco.iterdir()) == []


def test_mac_non_dice_espelli_a_macchina_accesa(clone: Path) -> None:
    finto = clone.parent / "finti" / "colima"
    finto.write_text(
        '#!/bin/sh\n[ "$1" = list ] && echo "limen      Running    aarch64" && exit 0\nexit 1\n'
    )
    env = "LIMEN_DISCO_DATI=/\nLIMEN_DOCKER_HOST=unix:///limen/colima/limen/docker.sock\n"
    esito, _ = _lancia(clone, env, "scripts/mac.sh", "ferma", LIMEN_MAC_PROVA="1")
    assert esito.returncode != 0
    assert "si può espellere" not in esito.stdout
