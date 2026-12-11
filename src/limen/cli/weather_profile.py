"""``limen weather-profile`` — il profilo meteo e il suo cancello (#862).

    limen weather-profile status
    limen weather-profile check [--base-url URL]

``status`` dice il profilo effettivo e l'URL di ogni endpoint, con quelli che
restano pubblici e gli ``OPENMETEO__*_URL`` scavalcati dal profilo.

``check`` è il cancello del passaggio a ``autonomous``: il canary di
``weather-check`` sull'istanza, e 0 solo se ogni consumatore che il profilo
commuta riceve dati (:data:`weather_canary.SWITCH_GATE`). Non scrive niente:
la riga ``OPENMETEO__PROFILE`` nel ``.env`` la scrive
``scripts/weather_profile.sh autonomous``, che chiama
questo comando prima e rifiuta se esce con 1. Lo script e non Python perché
su un host nuovo c'è solo Docker: ``limen`` gira nel container del worker,
che il ``.env`` dell'host non lo vede.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from limen.cli.weather_check import build_probes, render
from limen.config.settings import get_settings
from limen.core.weather_canary import NOT_GATED, ProbeResult, switch_decision
from limen.integrations._http import SharedHttpClient
from limen.integrations.openmeteo.profile import (
    DEFAULT_INSTANCE_URL,
    INSTANCE_PATHS,
    PUBLIC_ONLY,
    ResolvedProfile,
    current,
    instance_urls,
)
from limen.integrations.openmeteo.weather_status import run_probe

ENV_KEY = "OPENMETEO__PROFILE"

ProbeRunner = Callable[[dict[str, str]], Awaitable[list[ProbeResult]]]


def describe(resolved: ResolvedProfile) -> list[str]:
    origine = ENV_KEY if resolved.declared else "OPENMETEO__*_URL singoli"
    righe = [f"profilo meteo: {resolved.name} (da {origine})"]
    for endpoint, url in resolved.urls.items():
        nota = "  [sempre pubblico]" if endpoint in PUBLIC_ONLY else ""
        righe.append(f"  {endpoint:<20} {url}{nota}")
    if resolved.ignored:
        righe.append(f"  ignorate perché {ENV_KEY} è impostato: {', '.join(resolved.ignored)}")
    if resolved.name == "mixed":
        righe.append(
            "  stato misto: scegli un profilo con scripts/weather_profile.sh autonomous o public"
        )
    return righe


async def _probe_instance(urls: dict[str, str]) -> list[ProbeResult]:
    client = await SharedHttpClient.get()
    results: list[ProbeResult] = []
    try:
        for probe in build_probes(datetime.now(UTC)):
            results.append(await run_probe(probe, urls[probe.endpoint], client))
    finally:
        await SharedHttpClient.aclose()
    return results


def status() -> int:
    print("\n".join(describe(current())))
    return 0


async def check(base_url: str | None = None, probe: ProbeRunner = _probe_instance) -> int:
    """Il canary sull'istanza; 0 solo se il passaggio a ``autonomous`` è ammesso."""
    base = base_url or get_settings().openmeteo.instance_url or DEFAULT_INSTANCE_URL
    print(f"canary sull'istanza {base} prima di passare ad autonomous")
    results = await probe(instance_urls(base))
    for result in results:
        print("\n".join(render(result)))
        if result.probe.name in NOT_GATED:
            print(f"      (non blocca il passaggio: {NOT_GATED[result.probe.name]})")
    decision = switch_decision(results)
    print()
    if not decision.allowed:
        print(
            "RIFIUTATO: questi consumatori non ricevono dati dall'istanza: "
            f"{', '.join(decision.failing)}. Il profilo resta {current().name}: "
            "guarda scripts/stack.sh compose logs openmeteo, poi riprova."
        )
        return 1
    print(
        f"ammesso: {', '.join(INSTANCE_PATHS)} possono passare all'istanza; "
        f"{', '.join(PUBLIC_ONLY)} restano pubblici (l'istanza non li serve)."
    )
    return 0
