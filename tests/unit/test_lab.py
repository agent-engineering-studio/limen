"""Il laboratorio degli esperimenti (#834): parametri, avanzamento, esito di una corsa."""

from __future__ import annotations

import json
import math
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from limen.cli import backtest, lab
from limen.config.settings import LabSettings
from limen.core import lab as core_lab
from limen.core.lab import ExposureWindow, command_hazard, exposure_window, overlaps
from limen.data.repos import esperimenti_repo as repo
from limen.data.repos import lab_holdout_repo as holdout_repo


@pytest.fixture(autouse=True)
def _senza_holdout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Il registro delle esposizioni sta nel database: qui una corsa non è finale."""

    async def _registra(*_a: Any, **_k: Any) -> bool:
        return False

    monkeypatch.setattr(holdout_repo, "register_exposure", _registra)


@pytest.fixture(autouse=True)
def _senza_impronta(monkeypatch: pytest.MonkeyPatch) -> None:
    """L'impronta legge il database: qui un valore fisso, e nessuna scrittura (#871)."""

    async def _corrente(*_a: Any, **_k: Any) -> tuple[str, dict[str, Any]]:
        return "f" * 64, {}

    async def _niente(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(lab.lab_fingerprint, "current", _corrente)
    monkeypatch.setattr(repo, "set_attempt_fingerprint", _niente)


def test_solo_variabili_del_comando_e_una_regione() -> None:
    ok = {"LIMEN_BACKTEST_AOI": "it-liguria", "LIMEN_BACKTEST_PIOGGIA": "emessa"}
    assert core_lab.valida("backtest", ok, []) == ok
    with pytest.raises(lab.ParametriNonValidiError, match="DB__DSN"):
        core_lab.valida("backtest", {**ok, "DB__DSN": "postgresql://altrove"}, [])
    with pytest.raises(lab.ParametriNonValidiError, match="una sola regione"):
        core_lab.valida("backtest", {"LIMEN_BACKTEST_AOI": "it-liguria,it-piemonte"}, [])
    with pytest.raises(lab.ParametriNonValidiError, match="una sola regione"):
        core_lab.valida("backtest", {"LIMEN_BACKTEST_PIOGGIA": "emessa"}, [])
    with pytest.raises(lab.ParametriNonValidiError, match="LIMEN_BACKTEST_AOI"):
        core_lab.valida("backtest-flood", {"LIMEN_BACKTEST_AOI": "it-liguria"}, [])
    flood = {
        "LIMEN_BACKTEST_FLOOD_AOI": "it-lombardia",
        "LIMEN_BACKTEST_FLOOD_PORTATE": "ewds",
        "LIMEN_BACKTEST_FLOOD_MODE": "observed",
    }
    assert core_lab.valida("backtest-flood", flood, []) == flood


def test_le_portate_vengono_dall_ewds_mai_dall_api_pubblica() -> None:
    """Un backtest delle alluvioni sull'API pubblica brucia la quota GloFAS della produzione."""
    with pytest.raises(lab.ParametriNonValidiError, match="PORTATE=ewds"):
        core_lab.valida("backtest-flood", {"LIMEN_BACKTEST_FLOOD_AOI": "it-lombardia"}, [])
    with pytest.raises(lab.ParametriNonValidiError, match="PORTATE=ewds"):
        core_lab.valida(
            "backtest-flood",
            {
                "LIMEN_BACKTEST_FLOOD_AOI": "it-lombardia",
                "LIMEN_BACKTEST_FLOOD_PORTATE": "open-meteo",
            },
            [],
        )


def test_le_alluvioni_solo_con_la_pioggia_osservata() -> None:
    """L'archivio delle previsioni emesse è sull'API pubblica (429 il 5/12/2026)."""
    for modo in (None, "issued", "both"):
        parametri = {
            "LIMEN_BACKTEST_FLOOD_AOI": "it-lombardia",
            "LIMEN_BACKTEST_FLOOD_PORTATE": "ewds",
        }
        if modo:
            parametri["LIMEN_BACKTEST_FLOOD_MODE"] = modo
        with pytest.raises(lab.ParametriNonValidiError, match="MODE=observed"):
            core_lab.valida("backtest-flood", parametri, [])


def test_il_codice_meno_nove_dice_la_memoria() -> None:
    assert "memoria" in lab.uscita(-9)
    assert lab.uscita(1) == "uscito con 1"


def test_solo_comandi_di_misura_e_opzioni_solo_a_chi_le_prende() -> None:
    with pytest.raises(lab.ParametriNonValidiError, match="non ammesso"):
        core_lab.valida("migrate", {}, [])
    with pytest.raises(lab.ParametriNonValidiError, match="non prende opzioni"):
        core_lab.valida("verifications-report", {}, ["--tutto"])
    assert core_lab.valida("misura", {}, ["--hazard", "wildfire"]) == {}


def test_lo_sfidante_non_passa_perche_promuove() -> None:
    """Quel backtest scrive il tag ``promoted``: la promozione è umana."""
    with pytest.raises(lab.ParametriNonValidiError, match="CHALLENGER"):
        core_lab.valida(
            "backtest", {"LIMEN_BACKTEST_AOI": "it-liguria", "LIMEN_BACKTEST_CHALLENGER": "3"}, []
        )


def test_il_programma_versionato_si_carica_e_ogni_corsa_e_eseguibile() -> None:
    p = core_lab.programma()
    numeri = [i.numero for i in p.issue]
    assert len(numeri) == len(set(numeri))
    assert {712, 713, 714, 825, 826} <= set(numeri)
    for issue in p.issue:
        for corsa in issue.corse:
            core_lab.valida(corsa.comando, corsa.parametri, corsa.argomenti)


def test_un_issue_ha_corse_o_il_motivo_del_blocco() -> None:
    with pytest.raises(ValueError, match="uno dei due"):
        core_lab.leggi_programma("issue: [{numero: 1, titolo: x}]")
    with pytest.raises(ValueError, match="non ammesso"):
        core_lab.leggi_programma(
            "issue: [{numero: 1, titolo: x, corse: [{nome: a, comando: migrate}]}]"
        )
    with pytest.raises(ValueError, match="ripetuti"):
        core_lab.leggi_programma(
            "issue: [{numero: 1, titolo: x, corse: [{nome: a, comando: verifications-report},"
            " {nome: a, comando: shadow-report}]}]"
        )


def test_i_parametri_dalla_riga_di_comando() -> None:
    assert lab.leggi_parametri(["LIMEN_BACKTEST_ANTICIPO=48", "LIMEN_BACKTEST_X = a=b"]) == {
        "LIMEN_BACKTEST_ANTICIPO": "48",
        "LIMEN_BACKTEST_X": "a=b",
    }
    with pytest.raises(lab.ParametriNonValidiError):
        lab.leggi_parametri(["LIMEN_BACKTEST_ANTICIPO"])


def test_l_avanzamento_viene_dalle_righe_json_del_backtest() -> None:
    riga = json.dumps(
        {"event": "backtest.avanzamento", "aoi_id": "it-liguria", "ore_fatte": 48, "ore_totali": 96}
    )
    assert lab.avanzamento_da_riga(riga) == {
        "fase": "replay",
        "aoi": "it-liguria",
        "ore_fatte": 48,
        "ore_totali": 96,
    }
    assert lab.avanzamento_da_riga(json.dumps({"event": "backtest.aoi.loaded"})) == {
        "fase": "backtest.aoi.loaded"
    }
    assert lab.avanzamento_da_riga(json.dumps({"event": "db.pool.init"})) is None
    assert lab.avanzamento_da_riga("Traceback (most recent call last):") is None


def test_l_ambiente_del_figlio_porta_i_log_json_e_la_cartella(tmp_path: Path) -> None:
    env = lab.ambiente({"PATH": "/bin"}, {"LIMEN_BACKTEST_AOI": "it-liguria"}, tmp_path)
    assert env == {
        "PATH": "/bin",
        "LIMEN_BACKTEST_AOI": "it-liguria",
        "LOG_JSON": "true",
        "LIMEN_REPORTS_DIR": str(tmp_path),
        "LIMEN_SENZA_DOTENV": "1",
        "LIMEN_SENZA_MIGRAZIONI": "1",
    }


# I nomi presenti nel container del laboratorio il 6/12/2026 (#873).
_IN_LAB = [
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "LLM__FEDELTA_ANTHROPIC_API_KEY",
    "LLM__LLAMACPP_API_KEY",
    "LLM__OLLAMA_API_KEY",
    "INSTALLAZIONE__TOKEN",
    "IOT__CITTADINI__DB_PASSWORD",
    "DB__TILES_PASSWORD",
    "NOTIFICATIONS__EMAIL__PASSWORD",
    "GEOSERVER_SOURCE__DB_DSN",
    "MCP_ADMIN_TOKEN",
    "GPG_KEY",
]
_DI_MISURA = [
    "DB__CONNECTION_STRING",
    "COPERNICUS__EWDS_KEY",
    "EGMS_SERVICE_KEY",
    "EGMS_SERVICE_KEY_FILE",
    "EGMS__SERVICE_KEY_FILE",
    "FIRMS_MAP_KEY",
    "OPENMETEO__ARCHIVE_URL",
    "LLM__LLAMACPP_BASE_URL",
    "PATH",
]


def test_una_corsa_non_eredita_le_credenziali_che_non_usa(tmp_path: Path) -> None:
    base = dict.fromkeys(_IN_LAB + _DI_MISURA, "x")
    env = lab.ambiente(base, {}, tmp_path)
    assert not set(_IN_LAB) & set(env)
    assert set(_DI_MISURA) <= set(env)


def test_una_credenziale_nuova_resta_fuori_finche_non_si_dichiara() -> None:
    assert core_lab.credenziale_esclusa("NUOVO_SERVIZIO__API_TOKEN")
    assert core_lab.credenziale_esclusa("backup__secret_access_key")
    assert not core_lab.credenziale_esclusa("COPERNICUS__CDSE_S3_SECRET_KEY")
    assert not core_lab.credenziale_esclusa("LIMEN_BACKTEST_AOI")


def _metriche(**kw: Any) -> dict[str, Any]:
    comuni = backtest.PerComune(
        eventi=9,
        colti_classe=5,
        carico_classe=0.121,
        soglia_carico=0.34,
        colti_carico=4,
        carico_effettivo=0.0958,
    )
    metro = backtest.MetricaComuni(finestra_ore=72, carico_massimo=0.1, obiettivo=0.9)
    base: dict[str, Any] = {
        "aoi_id": "it-liguria",
        "start": datetime(2024, 2, 3, tzinfo=UTC),
        "end": datetime(2024, 12, 31, 23, tzinfo=UTC),
        "motore": "V1",
        "configurazione": "pioggia emessa",
        "cells_scored": 5884,
        "truth_events": 12,
        "alerts_total": 100,
        "hits": 6,
        "false_alarms": 90,
        "misses": 6,
        "hit_rate": 0.5,
        "far": 0.9,
        "mean_lead": 30.0,
        "quota_allertate": 0.1,
        "a_carico": (0.4, 0.05, 3),
        "comuni": comuni,
        "metro_comuni": metro,
    }
    return backtest.metriche_report(**{**base, **kw})


def test_le_metriche_sono_i_numeri_del_report_strutturati() -> None:
    m = _metriche()
    assert m["per_comune"] == {
        "eventi": 9,
        "finestra_ore": 72,
        "colti_classe": 5,
        "carico_classe": 0.121,
        "carico_massimo": 0.1,
        "obiettivo": 0.9,
        "soglia_carico": 0.34,
        "colti_carico": 4,
        "carico_effettivo": 0.0958,
        "mancati": 0,
    }
    assert m["per_cella"]["a_parita_di_carico"] == {
        "soglia": 0.4,
        "carico_effettivo": 0.05,
        "colte": 3,
    }
    assert json.loads(json.dumps(m)) == m
    assert _metriche(comuni=None)["per_comune"] is None


def test_il_report_ha_le_sue_metriche_accanto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backtest, "REPORTS_DIR", tmp_path)
    m = _metriche()
    out = backtest._write_report(
        aoi_id="it-liguria",
        start=datetime(2024, 2, 3, tzinfo=UTC),
        end=datetime(2024, 12, 31, 23, tzinfo=UTC),
        cells_scored=5884,
        truth_events=12,
        alerts_total=100,
        hits=6,
        false_alarms=90,
        misses=6,
        hit_rate=0.5,
        far=0.9,
        mean_lead=30.0,
        thresholds_hit_min=None,
        thresholds_far_max=None,
        thresholds_lead_min=18,
        quota_allertate=0.1,
        configurazione="pioggia emessa",
        a_carico=(0.4, 0.05, 3),
        comuni=backtest.PerComune(9, 5, 0.121, 0.34, 4, 0.0958),
        metro_comuni=backtest.MetricaComuni(finestra_ore=72, carico_massimo=0.1, obiettivo=0.9),
    )
    metriche, report, prov = lab.risultato(tmp_path)
    assert metriche["per_comune"] == m["per_comune"]
    assert report == out.read_text(encoding="utf-8")
    assert "44.44% (4)" in report
    assert prov is not None and prov["report"] == out.name


def test_senza_report_la_corsa_non_e_finita(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        lab.risultato(tmp_path)


def test_un_comando_senza_metriche_ha_il_suo_report(tmp_path: Path) -> None:
    (tmp_path / "verifiche_2026-12-05.md").write_text("# verifiche", encoding="utf-8")
    metriche, report, prov = lab.risultato(tmp_path)
    assert (metriche, report, prov) == (None, "# verifiche", None)


class _Registro:
    def __init__(self) -> None:
        self.avanzamenti: list[dict[str, Any]] = []
        self.chiusura: dict[str, Any] = {}
        self.battiti = 0

    async def avanza(self, _id: int, a: dict[str, Any]) -> None:
        self.avanzamenti.append(dict(a))

    async def chiudi(self, _id: int, **kw: Any) -> None:
        self.chiusura = kw

    async def battito(self, _id: int, _runner: str) -> None:
        self.battiti += 1


def _esperimento(
    parametri: dict[str, str], comando: str = "backtest", argomenti: list[str] | None = None
) -> repo.Esperimento:
    adesso = datetime.now(UTC)
    return repo.Esperimento(
        id=7,
        nome="prova",
        descrizione="",
        hazard_type="landslide",
        comando=comando,
        parametri=parametri,
        argomenti=argomenti or [],
        issue=None,
        stato="in_corso",
        priorita=0,
        creato_at=adesso,
        iniziato_at=adesso,
        finito_at=None,
        avanzamento=None,
        metriche=None,
        provenienza=None,
        errore=None,
        decisione=None,
        decisione_nota=None,
        decisione_at=None,
        tentativo=1,
    )


def _figlio_finto(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, codice: str) -> None:
    """Il figlio è un Python che recita il backtest: righe JSON, poi un report."""
    script = tmp_path / "finto.py"
    script.write_text(codice, encoding="utf-8")
    vero = lab.asyncio.create_subprocess_exec

    async def _exec(*_args: Any, **kw: Any) -> Any:
        # Il finto riceve comando e opzioni come il vero `limen.cli.main`.
        return await vero(sys.executable, str(script), *_args[3:], **kw)

    monkeypatch.setattr(lab.asyncio, "create_subprocess_exec", _exec)


async def test_una_corsa_riuscita_porta_avanzamento_e_metriche(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registro = _Registro()
    monkeypatch.setattr(repo, "avanza", registro.avanza)
    monkeypatch.setattr(repo, "chiudi", registro.chiudi)
    monkeypatch.setattr(repo, "battito", registro.battito)
    _figlio_finto(
        monkeypatch,
        tmp_path,
        "import json, os, pathlib\n"
        "d = pathlib.Path(os.environ['LIMEN_REPORTS_DIR'])\n"
        "aoi = os.environ['LIMEN_BACKTEST_AOI']\n"
        "print(json.dumps({'event': 'backtest.avanzamento', 'aoi_id': aoi,"
        " 'ore_fatte': 24, 'ore_totali': 48}))\n"
        "(d / 'r.md').write_text('# report')\n"
        "(d / 'r.metriche.json').write_text(json.dumps({'per_comune': {'eventi': 1}}))\n",
    )
    cfg = LabSettings(cartella=tmp_path / "lab", avanzamento_secondi=0.001)
    stato = await lab.esegui_uno(
        _esperimento({"LIMEN_BACKTEST_AOI": "it-liguria"}), cfg, runner="prova"
    )
    assert stato == "finito"
    assert registro.avanzamenti[0]["ore_fatte"] == 24
    assert registro.avanzamenti[0]["aoi"] == "it-liguria"
    assert registro.chiusura["stato"] == "finito"
    assert registro.chiusura["metriche"] == {"per_comune": {"eventi": 1}}
    assert registro.chiusura["report"] == "# report"
    assert (tmp_path / "lab" / "7" / "1" / "corsa.log").exists()
    assert registro.chiusura["codice_uscita"] == 0
    assert registro.chiusura["risorse"]["durata_s"] >= 0


async def test_le_opzioni_arrivano_al_comando_e_basta_il_report(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registro = _Registro()
    monkeypatch.setattr(repo, "avanza", registro.avanza)
    monkeypatch.setattr(repo, "chiudi", registro.chiudi)
    monkeypatch.setattr(repo, "battito", registro.battito)
    _figlio_finto(
        monkeypatch,
        tmp_path,
        "import os, pathlib, sys\n"
        "d = pathlib.Path(os.environ['LIMEN_REPORTS_DIR'])\n"
        "(d / 'misura.md').write_text(' '.join(sys.argv[1:]))\n",
    )
    e = _esperimento({}, comando="misura", argomenti=["--hazard", "wildfire"])
    assert (
        await lab.esegui_uno(e, LabSettings(cartella=tmp_path / "lab"), runner="prova") == "finito"
    )
    assert registro.chiusura["report"] == "misura --hazard wildfire"
    assert registro.chiusura["metriche"] is None


async def test_una_corsa_che_muore_e_fallita_con_le_ultime_righe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registro = _Registro()
    monkeypatch.setattr(repo, "avanza", registro.avanza)
    monkeypatch.setattr(repo, "chiudi", registro.chiudi)
    monkeypatch.setattr(repo, "battito", registro.battito)
    _figlio_finto(monkeypatch, tmp_path, "import sys\nprint('MemoryError')\nsys.exit(137)\n")
    cfg = LabSettings(cartella=tmp_path / "lab")
    stato = await lab.esegui_uno(
        _esperimento({"LIMEN_BACKTEST_AOI": "it-liguria"}), cfg, runner="prova"
    )
    assert stato == "fallito"
    assert registro.chiusura["stato"] == "fallito"
    assert "uscito con 137" in registro.chiusura["errore"]
    assert "MemoryError" in registro.chiusura["errore"]


async def test_una_corsa_troppo_lunga_si_ferma(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registro = _Registro()
    monkeypatch.setattr(repo, "avanza", registro.avanza)
    monkeypatch.setattr(repo, "chiudi", registro.chiudi)
    monkeypatch.setattr(repo, "battito", registro.battito)
    _figlio_finto(monkeypatch, tmp_path, "import time\ntime.sleep(30)\n")
    cfg = LabSettings(cartella=tmp_path / "lab", durata_massima_ore=0.5 / 3600)
    stato = await lab.esegui_uno(
        _esperimento({"LIMEN_BACKTEST_AOI": "it-liguria"}), cfg, runner="prova"
    )
    assert stato == "fallito"
    assert "fermato" in registro.chiusura["errore"]


def test_le_variabili_del_backtest_della_shell_non_passano(tmp_path: Path) -> None:
    """Uno sfidante esportato nella shell non deve rendere promovente ogni corsa."""
    base = {"PATH": "/bin", "LIMEN_BACKTEST_CHALLENGER": "7", "LIMEN_BACKTEST_START": "2020-01-01"}
    env = lab.ambiente(base, {"LIMEN_BACKTEST_AOI": "it-liguria"}, tmp_path)
    assert "LIMEN_BACKTEST_CHALLENGER" not in env
    assert "LIMEN_BACKTEST_START" not in env
    assert env["LIMEN_BACKTEST_AOI"] == "it-liguria"
    # Né il .env del checkout le rimette, né il figlio migra al posto dell'API.
    assert env["LIMEN_SENZA_DOTENV"] == "1"
    assert env["LIMEN_SENZA_MIGRAZIONI"] == "1"


async def test_una_riga_con_parametri_non_ammessi_non_parte(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registro = _Registro()
    monkeypatch.setattr(repo, "chiudi", registro.chiudi)
    monkeypatch.setattr(repo, "battito", registro.battito)
    e = _esperimento({"LIMEN_BACKTEST_AOI": "it-liguria", "LIMEN_BACKTEST_CHALLENGER": "7"})
    assert await lab.esegui_uno(e, LabSettings(cartella=tmp_path), runner="prova") == "fallito"
    assert "CHALLENGER" in registro.chiusura["errore"]


def test_una_soglia_infinita_diventa_null_e_il_json_resta_valido() -> None:
    m = _metriche(
        a_carico=(math.inf, 0.0, 0),
        comuni=backtest.PerComune(3, 0, 0.0, math.inf, 0, 0.0),
    )
    assert m["per_comune"]["soglia_carico"] is None
    assert m["per_cella"]["a_parita_di_carico"]["soglia"] is None
    json.dumps(m, allow_nan=False)


async def test_un_tentativo_nuovo_non_cancella_i_file_del_precedente(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """#871: il runner cancellava i file della cartella dell'id a ogni corsa."""
    from dataclasses import replace

    registro = _Registro()
    monkeypatch.setattr(repo, "avanza", registro.avanza)
    monkeypatch.setattr(repo, "chiudi", registro.chiudi)
    monkeypatch.setattr(repo, "battito", registro.battito)
    _figlio_finto(
        monkeypatch,
        tmp_path,
        "import os, pathlib\n"
        "d = pathlib.Path(os.environ['LIMEN_REPORTS_DIR'])\n"
        "(d / 'misura.md').write_text(d.name)\n",
    )
    cfg = LabSettings(cartella=tmp_path / "lab")
    e = _esperimento({}, comando="misura")
    assert await lab.esegui_uno(e, cfg, runner="prova") == "finito"
    assert await lab.esegui_uno(replace(e, tentativo=2), cfg, runner="prova") == "finito"
    assert (tmp_path / "lab" / "7" / "1" / "misura.md").read_text() == "1"
    assert (tmp_path / "lab" / "7" / "2" / "misura.md").read_text() == "2"


async def test_il_battito_arriva_anche_senza_righe_di_avanzamento(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Il caricamento di una regione grande tace per minuti: il runner resta vivo."""
    registro = _Registro()
    monkeypatch.setattr(repo, "avanza", registro.avanza)
    monkeypatch.setattr(repo, "chiudi", registro.chiudi)
    monkeypatch.setattr(repo, "battito", registro.battito)
    _figlio_finto(
        monkeypatch,
        tmp_path,
        "import os, pathlib, time\n"
        "time.sleep(0.3)\n"
        "pathlib.Path(os.environ['LIMEN_REPORTS_DIR'], 'm.md').write_text('x')\n",
    )
    cfg = LabSettings(cartella=tmp_path / "lab", avanzamento_secondi=0.05)
    assert await lab.esegui_uno(_esperimento({}, comando="misura"), cfg, runner="r") == "finito"
    assert registro.battiti >= 2
    assert registro.avanzamenti == []


def test_le_risorse_da_proc() -> None:
    status = "Name:\tlimen\nVmPeak:\t 9000 kB\nVmHWM:\t 1153434 kB\nVmRSS:\t 1000 kB\n"
    # Il nome fra parentesi può avere spazi; utime e stime sono i campi 14 e 15.
    stat = "42 (python -m x) S " + " ".join(["0"] * 10) + " 250 50 0 0"
    assert lab.risorse_da_proc(status, stat, 100) == {"picco_gb": 1.1, "cpu_s": 3.0}
    assert lab.risorse_da_proc("", "", 100) == {}


def test_l_identita_ignora_nome_e_ordine_dei_parametri() -> None:
    from limen.core.lab import identita

    a = identita("backtest", "landslide", {"B": "2", "A": "1"}, [])
    assert a == identita("backtest", "landslide", {"A": "1", "B": "2"}, [])
    assert a != identita("backtest", "landslide", {"A": "1", "B": "3"}, [])
    assert a != identita("backtest", "flood", {"A": "1", "B": "2"}, [])
    assert a != identita("backtest", "landslide", {"A": "1", "B": "2"}, ["--x"])
    assert len(a) == 64


def test_ogni_runner_ha_un_nome_suo() -> None:
    assert lab.identificativo_runner() != lab.identificativo_runner()


async def test_a_budget_esaurito_la_corsa_non_parte(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registro = _Registro()
    monkeypatch.setattr(repo, "chiudi", registro.chiudi)

    async def _esaurito(*_a: Any, **_k: Any) -> bool:
        raise holdout_repo.HoldoutExhaustedError("periodo sigillato landslide: 3/3")

    monkeypatch.setattr(holdout_repo, "register_exposure", _esaurito)
    stato = await lab.esegui_uno(
        _esperimento({"LIMEN_BACKTEST_AOI": "it-liguria"}),
        LabSettings(cartella=tmp_path / "lab"),
        runner="prova",
    )
    assert stato == "fallito"
    assert not (tmp_path / "lab").exists()


def test_la_finestra_di_un_backtest_viene_dai_parametri() -> None:
    oggi = date(2026, 12, 7)
    w = exposure_window(
        "backtest",
        {"LIMEN_BACKTEST_START": "2025-10-01T00:00:00Z", "LIMEN_BACKTEST_END": "2027-03-01"},
        [],
        oggi,
    )
    assert w == ExposureWindow(date(2025, 10, 1), oggi, tuning=True)
    senza_fine = exposure_window("backtest-flood", {}, [], oggi)
    assert senza_fine.ends_on == oggi and senza_fine.starts_on is None
    assert not exposure_window("verifications-report", {}, [], oggi).tuning


def test_una_misura_sceglie_sugli_anni_della_verifica() -> None:
    oggi = date(2026, 12, 7)
    args = ["--hazard", "flood", "--estimate", "2021-2023", "--verify", "2024-2026"]
    w = exposure_window("misura", {}, args, oggi)
    assert w == ExposureWindow(date(2024, 1, 1), oggi, tuning=True)
    assert command_hazard("misura", None, args) == "flood"
    coltivi = exposure_window("measure-crop-burning", {}, ["--verify=2023-2024"], oggi)
    assert coltivi.ends_on == date(2024, 12, 31) and coltivi.tuning
    assert exposure_window("measure-crop-burning", {}, [], oggi).starts_on == date(2024, 1, 1)


def test_il_pericolo_del_comando_vince_sulla_riga() -> None:
    assert command_hazard("backtest", "flood", []) == "landslide"
    assert command_hazard("verifications-report", None, []) is None
    assert command_hazard("benchmark", "flood", []) == "flood"


def test_overlaps() -> None:
    w = ExposureWindow(date(2026, 1, 1), date(2026, 12, 7), tuning=True)
    assert overlaps(w, date(2026, 12, 7), None)
    assert not overlaps(w, date(2026, 12, 8), None)
    assert not overlaps(w, date(2025, 1, 1), date(2025, 12, 31))
    assert overlaps(
        ExposureWindow(None, date(2026, 1, 1), True), date(2025, 1, 1), date(2025, 2, 1)
    )
