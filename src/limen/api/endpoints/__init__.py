"""HTTP endpoint groups.

Each module contributes an :class:`fastapi.APIRouter` aggregated in
:func:`limen.api.endpoints.all_routers`.
"""

from collections.abc import Iterable

from fastapi import APIRouter

from limen.api.endpoints import (
    a2a,
    alerts,
    aoi,
    comune_alerts,
    comuni,
    contributi,
    ems,
    events_atlas,
    health,
    installazione,
    lab,
    layers,
    notifications,
    observatory,
    pluviometri,
    radar,
    regioni,
    risk,
    satellite,
    sensori,
    situation,
    sources,
    standard,
    status,
    susceptibility,
    tiles,
    weather,
    workspace,
)


def all_routers() -> Iterable[APIRouter]:
    return (
        health.router,
        aoi.router,
        risk.router,
        alerts.router,
        tiles.router,
        a2a.router,
        comune_alerts.router,
        comuni.router,
        regioni.router,
        status.router,
        contributi.router,
        sensori.router,
        installazione.router,
        standard.router,
        radar.router,
        pluviometri.router,
        ems.router,
        lab.router,
        sources.router,
        weather.router,
        events_atlas.router,
        layers.router,
        situation.router,
        satellite.router,
        susceptibility.router,
        observatory.router,
        notifications.router,
        workspace.router,
    )


__all__ = ["all_routers"]
