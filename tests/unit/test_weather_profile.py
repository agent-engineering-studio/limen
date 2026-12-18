"""Il profilo meteo (#862): un interruttore, nessuno stato mezzo e mezzo,
canary prima di ``autonomous`` e rollback idempotente su ``public``."""

from __future__ import annotations

import os
import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from limen.cli import weather_profile as wp
from limen.config.settings import OpenMeteoSettings, get_settings
from limen.core.weather_canary import (
    NOT_GATED,
    SWITCH_GATE,
    Probe,
    ProbeResult,
    SeriesCount,
    switch_decision,
)
from limen.integrations.openmeteo import client as meteo_client
from limen.integrations.openmeteo import flood as meteo_flood
from limen.integrations.openmeteo import profile

_TUTTE = (
    "OPENMETEO__PROFILE",
    "OPENMETEO__INSTANCE_URL",
    "OPENMETEO__FORECAST_URL",
    "OPENMETEO__ARCHIVE_URL",
    "OPENMETEO__FLOOD_URL",
    "OPENMETEO__MARINE_URL",
    "OPENMETEO__PREVIOUS_RUNS_URL",
    "OPENMETEO__HISTORICAL_FORECAST_URL",
    "OPENMETEO__MODELS",
)


@pytest.fixture(autouse=True)
def _env_pulito(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # A vuoto e non `delenv`: `Settings` legge anche il `.env` della macchina.
    for chiave in _TUTTE:
        monkeypatch.setenv(chiave, "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# --- risoluzione degli URL ---------------------------------------------------


def test_senza_profilo_ne_url_tutto_pubblico() -> None:
    r = profile.resolve(OpenMeteoSettings())
    assert r.declared is None
    assert r.name == "public"
    assert r.urls == profile.PUBLIC_URLS
    assert r.ignored == ()


def test_autonomous_commuta_i_quattro_endpoint_insieme() -> None:
    r = profile.resolve(OpenMeteoSettings(profile="autonomous"))
    assert r.name == "autonomous"
    assert r.urls["forecast"] == "http://openmeteo:8080/v1/forecast"
    assert r.urls["archive"] == "http://openmeteo:8080/v1/archive"
    assert r.urls["flood"] == "http://openmeteo:8080/v1/flood"
    assert r.urls["marine"] == "http://openmeteo:8080/v1/marine"
    # Quello che l'istanza non serve resta pubblico, esplicitamente.
    assert set(profile.PUBLIC_ONLY) == {"previous_runs", "historical_forecast"}
    for endpoint in profile.PUBLIC_ONLY:
        assert r.urls[endpoint] == profile.PUBLIC_URLS[endpoint]


def test_autonomous_usa_instance_url() -> None:
    r = profile.resolve(OpenMeteoSettings(profile="autonomous", instance_url="http://meteo:9/"))
    assert r.urls["flood"] == "http://meteo:9/v1/flood"


def test_il_profilo_vince_sugli_url_singoli_e_li_elenca() -> None:
    om = OpenMeteoSettings(
        profile="public",
        forecast_url="http://openmeteo:8080/v1/forecast",
        marine_url="http://openmeteo:8080/v1/marine",
    )
    r = profile.resolve(om)
    assert r.name == "public"
    assert all(r.urls[e] == profile.PUBLIC_URLS[e] for e in profile.INSTANCE_PATHS)
    assert r.ignored == ("OPENMETEO__FORECAST_URL", "OPENMETEO__MARINE_URL")


def test_autonomous_scavalca_un_url_singolo_pubblico() -> None:
    om = OpenMeteoSettings(profile="autonomous", archive_url=profile.PUBLIC_URLS["archive"])
    r = profile.resolve(om)
    assert r.urls["archive"] == "http://openmeteo:8080/v1/archive"
    assert r.ignored == ("OPENMETEO__ARCHIVE_URL",)


def test_url_singoli_in_parte_propri_sono_mixed() -> None:
    r = profile.resolve(OpenMeteoSettings(forecast_url="http://openmeteo:8080/v1/forecast"))
    assert r.name == "mixed"
    tutti = profile.resolve(
        OpenMeteoSettings(
            **{f"{e}_url": f"http://openmeteo:8080{p}" for e, p in profile.INSTANCE_PATHS.items()}
        )
    )
    assert tutti.name == "autonomous"
    assert tutti.declared is None


def test_url_singolo_delle_corse_passate_resta_rispettato() -> None:
    om = OpenMeteoSettings(profile="autonomous", previous_runs_url="http://altro/v1/forecast")
    assert profile.resolve(om).urls["previous_runs"] == "http://altro/v1/forecast"


def test_profilo_vuoto_dal_compose_vuol_dire_non_scelto(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__PROFILE", "")
    get_settings.cache_clear()
    assert get_settings().openmeteo.profile is None


def test_profilo_sconosciuto_si_rifiuta() -> None:
    with pytest.raises(ValueError):
        OpenMeteoSettings.model_validate({"profile": "cloud"})


def test_il_codice_segue_il_profilo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__PROFILE", "autonomous")
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "https://api.open-meteo.com/v1/forecast")
    get_settings.cache_clear()
    assert meteo_client.forecast_url() == "http://openmeteo:8080/v1/forecast"
    assert meteo_flood.flood_url() == "http://openmeteo:8080/v1/flood"
    assert meteo_client.previous_runs_url() == meteo_client.PREVIOUS_RUNS_URL
    # Un'istanza va nominata: senza OPENMETEO__MODELS, il modello sincronizzato.
    assert meteo_client.weather_model() == profile.AUTONOMOUS_MODEL
    assert profile.on_instance("archive")
    assert not profile.on_instance("historical_forecast")

    monkeypatch.setenv("OPENMETEO__PROFILE", "public")
    get_settings.cache_clear()
    assert meteo_client.forecast_url() == meteo_client.FORECAST_URL
    assert meteo_client.weather_model() is None
    assert not profile.on_instance("forecast")


# --- cancello del canary -----------------------------------------------------


def _result(name: str, *, ok: bool = True, error: str | None = None) -> ProbeResult:
    probe = Probe(
        name=name, consumer="c", endpoint="forecast", block="hourly", variables=("x",), params={}
    )
    known = 3 if ok else 0
    counts = [] if error else [SeriesCount(series="x", known=known, total=3)]
    return ProbeResult(probe=probe, url="u", counts=counts, error=error)


def test_il_cancello_passa_se_ogni_consumatore_commutato_riceve_dati() -> None:
    results = [_result(n) for n in SWITCH_GATE]
    # rain-models e cerra vuoti non fermano il passaggio: hanno il loro motivo.
    results += [_result(n, ok=False) for n in NOT_GATED]
    assert switch_decision(results).allowed


def test_il_cancello_rifiuta_una_serie_vuota_o_una_richiesta_fallita() -> None:
    results = [_result(n) for n in SWITCH_GATE if n not in ("glofas", "marine")]
    results += [_result("glofas", ok=False), _result("marine", error="HTTP 503")]
    d = switch_decision(results)
    assert not d.allowed
    assert d.failing == ("glofas", "marine")


def test_il_cancello_rifiuta_una_sonda_mancante() -> None:
    d = switch_decision([_result(n) for n in SWITCH_GATE if n != "sweep"])
    assert not d.allowed
    assert d.failing == ("sweep",)
    assert not switch_decision([]).allowed


def test_cancello_e_esclusi_non_si_sovrappongono() -> None:
    assert not set(SWITCH_GATE) & set(NOT_GATED)


async def test_check_rifiuta_se_un_consumatore_commutato_e_a_secco(
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen: list[dict[str, str]] = []

    async def canary(urls: dict[str, str]) -> list[ProbeResult]:
        seen.append(urls)
        return [_result(n, ok=n != "archive-era5") for n in SWITCH_GATE]

    assert await wp.check("http://127.0.0.1:8085", probe=canary) == 1
    assert seen == [profile.instance_urls("http://127.0.0.1:8085")]
    assert "RIFIUTATO" in capsys.readouterr().out


async def test_check_ammette_con_il_cancello_verde_sull_istanza_di_default() -> None:
    seen: list[dict[str, str]] = []

    async def canary(urls: dict[str, str]) -> list[ProbeResult]:
        seen.append(urls)
        return [_result(n) for n in SWITCH_GATE] + [_result("archive-cerra", ok=False)]

    assert await wp.check(None, probe=canary) == 0
    assert seen[0]["forecast"] == "http://openmeteo:8080/v1/forecast"


# --- lo script che scrive il .env -------------------------------------------

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "weather_profile.sh"


def _script(env: Path, profilo: str) -> subprocess.CompletedProcess[str]:
    # WEATHER_RECREATE=0: niente docker. Il ramo `autonomous` chiede il canary
    # al worker o a uv, e la sua logica è provata sopra su `check`.
    return subprocess.run(
        ["bash", str(_SCRIPT), profilo],
        env={**os.environ, "WEATHER_ENV_FILE": str(env), "WEATHER_RECREATE": "0"},
        capture_output=True,
        text=True,
        check=False,
    )


def test_rollback_public_scrive_una_riga_e_tiene_i_permessi(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "SEGRETO=x\n#OPENMETEO__PROFILE=autonomous\n"
        "OPENMETEO__PROFILE=autonomous\nOPENMETEO__PROFILE=altro\n"
    )
    env.chmod(0o600)
    assert _script(env, "public").returncode == 0
    assert env.read_text() == (
        "SEGRETO=x\n#OPENMETEO__PROFILE=autonomous\nOPENMETEO__PROFILE=public\n"
    )
    assert stat.S_IMODE(env.stat().st_mode) == 0o600


def test_rollback_public_e_idempotente(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("SEGRETO=x\n")
    assert _script(env, "public").returncode == 0
    primo = env.read_text()
    assert primo.endswith("OPENMETEO__PROFILE=public\n")
    secondo = _script(env, "public")
    assert secondo.returncode == 0
    assert "già impostato" in secondo.stdout
    assert env.read_text() == primo


def test_lo_script_rifiuta_un_profilo_sconosciuto(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("")
    assert _script(env, "cloud").returncode == 2
    assert env.read_text() == ""

@pytest.mark.parametrize("esito_canary", [0, 1])
def test_preflight_senza_worker_controlla_in_compose(tmp_path: Path, esito_canary: int) -> None:
    env = tmp_path / ".env"
    env.write_text("OPENMETEO__PROFILE=public\n")
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\necho "$@"\nexit "$CANARY_ESITO"\n')
    docker.chmod(0o700)
    risultato = subprocess.run(
        ["bash", str(_SCRIPT), "autonomous"],
        env=os.environ
        | {
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "WEATHER_ENV_FILE": str(env),
            "LIMEN_COMPOSE": "-p limen-test",
            "WEATHER_RECREATE": "0",
            "LIMEN_WEATHER_PREFLIGHT": "1",
            "CANARY_ESITO": str(esito_canary),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert "compose -p limen-test run -T --rm --no-deps core limen weather-profile check" in (
        risultato.stdout
    )
    assert "exec" not in risultato.stdout
    assert risultato.returncode == esito_canary
    assert (
        env.read_text()
        == f"OPENMETEO__PROFILE={'public' if esito_canary else 'autonomous'}\n"
    )
