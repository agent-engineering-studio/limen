"""``limen weather-check`` — il meteo che i consumatori chiedono risponde davvero? (#862)

Un 200 non basta: un'istanza Open-Meteo che non ha un modello o una variabile
risponde 200 con la serie tutta ``null``. Misurato il 7/12/2026 (audit #852):
``/v1/archive?models=cerra`` 0/48 valori, ``era5_land`` pioggia e vento 0/48,
mentre il vecchio ``meteo-check`` — solo ``/v1/forecast``, senza ``models`` —
passava. Questo canary chiede, per ogni consumatore, **le sue variabili con i
suoi modelli**, sugli URL configurati (previsione, archivio, portate, onde), e
conta i valori non nulli di ogni serie.

Esce con 1 se una serie è vuota (o bucata, per chi scarta le serie con un
``null``) o una richiesta fallisce: è un cancello, non
solo una diagnosi. Ogni riga dice se il dato è indispensabile al punteggio o
facoltativo, ma anche una serie facoltativa vuota fa fallire il controllo: è
un consumatore che riceve zero valori senza errore.

Non tocca il database né l'object store. ``--base-url`` punta tutte le sonde
alla stessa istanza (``scripts/openmeteo_sync.sh --check`` la usa dall'host, dove i nomi di
rete dei container non risolvono); senza, valgono gli URL che il codice usa.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx

from limen.core import weather_canary
from limen.core.weather_canary import (
    ChainLink,
    Probe,
    ProbeResult,
    SeriesCount,
    chain_choice,
    count_series,
    exit_code,
    render_chain,
)
from limen.integrations._http import SharedHttpClient
from limen.integrations.openmeteo.client import weather_model
from limen.integrations.openmeteo.profile import PUBLIC_ONLY
from limen.integrations.openmeteo.profile import current as current_profile
from limen.integrations.openmeteo.redundancy import RunHealth, default_health, sweep_chain
from limen.integrations.openmeteo.weather_status import chain_link, resolve_urls, run_probe

__all__ = [
    "Probe",
    "ProbeResult",
    "SeriesCount",
    "build_probes",
    "check_chain",
    "count_series",
    "exit_code",
    "profile_header",
    "render",
    "resolve_urls",
    "run",
    "run_probe",
]


def build_probes(today: datetime) -> list[Probe]:
    """Le richieste dei consumatori, con il modello operativo configurato."""
    return weather_canary.build_probes(today, weather_model())


async def check_chain(
    url: str, client: httpx.AsyncClient, now: datetime, health: RunHealth
) -> list[ChainLink]:
    """Lo stato di ogni modello della catena, con le regole dello sweep.

    Un modello dalla corsa ferma si salta senza chiederlo, come fa lo sweep.
    """
    chain = sweep_chain()
    stalled = await health.stalled_models([m for m in chain if m is not None], now)
    links: list[ChainLink] = []
    for model in chain:
        if model is not None and model in stalled:
            links.append(ChainLink(model, "stalled_run"))
        else:
            links.append(await chain_link(model, url, client, now))
    return links


def render(result: ProbeResult) -> list[str]:
    probe = result.probe
    stato = "ok  " if result.ok else "FAIL"
    peso = "indispensabile" if probe.required else "facoltativo"
    modelli = ",".join(probe.models) or "(nessuno)"
    righe = [
        f"{stato}  {probe.name:<14} {peso:<14} {result.seconds:5.2f}s  {probe.consumer}",
        f"      {result.url}  models={modelli}",
    ]
    if result.error is not None:
        righe.append(f"      richiesta fallita — {result.error}")
        return righe
    largo = max((len(c.series) for c in result.counts), default=0)
    for c in result.counts:
        if c.ok:
            esito = f"{c.known}/{c.total}"
        elif c.known == 0:
            esito = f"VUOTA ({c.known}/{c.total}) — l'istanza non ha questa serie"
        else:
            esito = f"INCOMPLETA ({c.known}/{c.total}) — il consumatore la scarta"
        righe.append(f"      {c.series:<{largo}}  {esito}")
    return righe


def profile_header(base_url: str | None) -> list[str]:
    """Il profilo in testa al canary (#862): che cosa si sta provando e che cosa no."""
    resolved = current_profile()
    righe = [f"profilo meteo: {resolved.name}"]
    if base_url:
        righe.append(f"  sonde su {base_url}, non sugli URL del profilo")
    if resolved.ignored:
        righe.append(f"  ignorate da OPENMETEO__PROFILE: {', '.join(resolved.ignored)}")
    for endpoint, perche in PUBLIC_ONLY.items():
        righe.append(f"  {endpoint}: sempre pubblico — {perche}")
    return righe


async def run(base_url: str | None = None) -> int:
    print("\n".join(profile_header(base_url)))
    print()
    urls = resolve_urls(base_url)
    client = await SharedHttpClient.get()
    results: list[ProbeResult] = []
    try:
        for probe in build_probes(datetime.now(UTC)):
            result = await run_probe(probe, urls[probe.endpoint], client)
            results.append(result)
            print("\n".join(render(result)))
        print()
        links = await check_chain(urls["forecast"], client, datetime.now(UTC), default_health())
        print("\n".join(render_chain(links)))
    finally:
        await SharedHttpClient.aclose()
    vuote = sum(1 for r in results if not r.ok)
    print()
    if vuote:
        print(f"{vuote}/{len(results)} consumatori senza dato: serie vuote o richieste fallite.")
    else:
        print(f"tutti i {len(results)} consumatori ricevono dati non nulli.")
    if chain_choice(links) is None:
        print("nessun modello della catena risponde: lo sweep resterebbe senza pioggia.")
        return 1
    return exit_code(results)
