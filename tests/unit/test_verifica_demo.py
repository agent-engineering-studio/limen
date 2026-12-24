"""Il controllo del pacchetto della demo prima che finisca online."""

from __future__ import annotations

import io
import subprocess
import sys
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from limen.demo.tile import VISTE
from tests.demo_di_prova import indicizza, scrivi_dati, verifica_demo

RADICE = Path(__file__).resolve().parents[2]
ADESSO = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
FRESCA = ADESSO - timedelta(hours=1)

PacchettoNonValidoError = verifica_demo.PacchettoNonValidoError


def _verifica(archivio: Path, destinazione: Path, tetto_mb: int = 200) -> list[str]:
    avvisi: list[str] = verifica_demo.verifica(
        archivio, destinazione, tetto_mb=tetto_mb, adesso=ADESSO
    )
    return avvisi


def _aggiungi(archivio: Path, membro: tarfile.TarInfo, contenuto: bytes = b"") -> None:
    """Riscrive l'archivio con un membro in più, come lo farebbe un tar ostile."""
    with tarfile.open(archivio, "r:gz") as tar:
        vecchi = [(m, tar.extractfile(m)) for m in tar.getmembers()]
        dati = [(m, f.read() if f else b"") for m, f in vecchi]
    membro.size = len(contenuto)
    with tarfile.open(archivio, "w:gz") as tar:
        for m, byte in [*dati, (membro, contenuto)]:
            tar.addfile(m, io.BytesIO(byte))


def _pacchetto(tmp_path: Path, guasto: str | None = None) -> Path:
    dati = tmp_path / "dati"
    quando = ADESSO + timedelta(minutes=11) if guasto == "data_futura" else FRESCA
    manifest = scrivi_dati(dati, quando)
    archivio = tmp_path / "demo-data.tar.gz"
    match guasto:
        case "manifest_assente":
            (dati / "manifest.json").unlink()
        case "sha_diverso":
            (dati / "api" / "aoi.json").write_text('{"aois": [1]}')
        case "file_json_diverso":
            (dati / "file.json").write_text((dati / "file.json").read_text() + "\n")
        case "file_in_piu":
            (dati / "api" / "intruso.json").write_text("{}")
        case "file_mancante":
            (dati / "api" / "aoi.json").unlink()
        case "formato_2":
            indicizza(dati, {**manifest, "formato": 2})
        case "tile_mancante":
            (dati / "tiles" / "regioni.pmtiles").unlink()
            indicizza(dati, manifest)
        case "tile_non_pmtiles":
            (dati / "tiles" / "regioni.pmtiles").write_bytes(b"<html>" * 30)
            indicizza(dati, manifest)
    verifica_demo.crea_archivio(dati, archivio)
    match guasto:
        case "percorso_con_punti_punti":
            _aggiungi(archivio, tarfile.TarInfo("../fuori.txt"), b"x")
        case "percorso_assoluto":
            _aggiungi(archivio, tarfile.TarInfo(str(tmp_path / "fuori.txt")), b"x")
        case "nome_doppio":
            _aggiungi(archivio, tarfile.TarInfo("./manifest.json"), b"{}")
        case "link_simbolico" | "link_fisico":
            link = tarfile.TarInfo("api/link.json")
            link.type = tarfile.SYMTYPE if guasto == "link_simbolico" else tarfile.LNKTYPE
            link.linkname = "aoi.json" if guasto == "link_simbolico" else "api/aoi.json"
            _aggiungi(archivio, link)
        case "archivio_troncato":
            archivio.write_bytes(archivio.read_bytes()[:200])
    return archivio


def test_un_pacchetto_buono_passa(tmp_path: Path) -> None:
    destinazione = tmp_path / "site" / "demo" / "data"

    assert _verifica(_pacchetto(tmp_path), destinazione) == []
    assert (destinazione / "manifest.json").is_file()
    assert (destinazione / "tiles" / "regioni.pmtiles").is_file()
    assert [p.name for p in destinazione.parent.iterdir()] == ["data"]


@pytest.mark.parametrize(
    "guasto",
    [
        "manifest_assente",
        "sha_diverso",
        "file_json_diverso",
        "file_in_piu",
        "file_mancante",
        "data_futura",
        "formato_2",
        "tile_mancante",
        "tile_non_pmtiles",
        "percorso_con_punti_punti",
        "percorso_assoluto",
        "nome_doppio",
        "link_simbolico",
        "link_fisico",
        "archivio_troncato",
    ],
)
def test_un_pacchetto_guasto_ferma_la_pubblicazione(tmp_path: Path, guasto: str) -> None:
    archivio = _pacchetto(tmp_path, guasto)
    uscita = tmp_path / "uscita"

    with pytest.raises(PacchettoNonValidoError):
        _verifica(archivio, uscita / "data")

    assert not uscita.exists() or list(uscita.iterdir()) == []
    assert not (tmp_path / "fuori.txt").exists()


def test_oltre_il_tetto_non_si_estrae_nulla(tmp_path: Path) -> None:
    """Il contenuto pesa più del tetto anche se l'archivio compresso ci sta."""
    dati = tmp_path / "dati"
    manifest = scrivi_dati(dati, FRESCA)
    (dati / "api" / "grosso.json").write_bytes(b"0" * 2_000_000)
    indicizza(dati, manifest)
    archivio = tmp_path / "demo-data.tar.gz"
    verifica_demo.crea_archivio(dati, archivio)
    assert archivio.stat().st_size < 1_000_000

    with pytest.raises(PacchettoNonValidoError, match="tetto"):
        _verifica(archivio, tmp_path / "uscita" / "data", tetto_mb=1)

    assert not (tmp_path / "uscita").exists()


def test_anche_l_archivio_ha_il_tetto(tmp_path: Path) -> None:
    with pytest.raises(PacchettoNonValidoError, match="archivio"):
        _verifica(_pacchetto(tmp_path), tmp_path / "data", tetto_mb=0)


def test_una_destinazione_che_esiste_non_si_tocca(tmp_path: Path) -> None:
    destinazione = tmp_path / "data"
    destinazione.mkdir()

    with pytest.raises(PacchettoNonValidoError, match="esiste"):
        _verifica(_pacchetto(tmp_path), destinazione)


def test_una_fotografia_vecchia_avvisa_ma_passa(tmp_path: Path) -> None:
    dati = tmp_path / "dati"
    scrivi_dati(dati, ADESSO - timedelta(hours=25))
    archivio = tmp_path / "demo-data.tar.gz"
    verifica_demo.crea_archivio(dati, archivio)

    avvisi = _verifica(archivio, tmp_path / "data")

    assert len(avvisi) == 1
    assert "24 ore" in avvisi[0]


def test_l_archivio_e_riproducibile(tmp_path: Path) -> None:
    dati = tmp_path / "dati"
    scrivi_dati(dati, FRESCA)
    (dati / ".DS_Store").write_bytes(b"x")
    (dati / "api" / "._aoi.json").write_bytes(b"x")
    primo, secondo = tmp_path / "uno.tar.gz", tmp_path / "due.tar.gz"
    verifica_demo.crea_archivio(dati, primo)
    (dati / "api" / "aoi.json").touch()
    verifica_demo.crea_archivio(dati, secondo)

    assert primo.read_bytes() == secondo.read_bytes()
    with tarfile.open(primo) as tar:
        nomi = tar.getnames()
        assert nomi == sorted(nomi)
        assert not [n for n in nomi if Path(n).name.startswith(".")]
        assert {(m.uid, m.gid, m.uname, m.gname, m.mtime) for m in tar} == {(0, 0, "", "", 0)}


def test_le_viste_sono_quelle_delle_tile() -> None:
    assert sorted(verifica_demo.VISTE) == sorted(VISTE)


def test_il_tetto_e_quello_del_contratto() -> None:
    yaml_demo = (RADICE / "src/limen/config/demo_export.yaml").read_text(encoding="utf-8")

    assert yaml.safe_load(yaml_demo)["tetto_mb"] == verifica_demo.TETTO_MB


def test_la_prova_di_pubblicazione_non_chiama_gh(tmp_path: Path) -> None:
    scrivi_dati(tmp_path / "data", datetime.now(UTC) - timedelta(hours=1))
    finto = tmp_path / "bin" / "gh"
    finto.parent.mkdir()
    finto.write_text(f"#!/bin/sh\ntouch {tmp_path}/chiamato\n")
    finto.chmod(0o755)

    esito = subprocess.run(
        ["bash", str(RADICE / "scripts/pubblica_demo.sh"), "--prova", str(tmp_path)],
        capture_output=True,
        text=True,
        env={"PATH": f"{finto.parent}:{Path(sys.executable).parent}:/usr/bin:/bin"},
        check=False,
    )

    assert esito.returncode == 0, esito.stderr
    assert "it-puglia" in esito.stdout
    assert not (tmp_path / "chiamato").exists()
