"""``limen build-graph`` — il grafo di drenaggio per cella, a mano (#831).

    limen build-graph                     # ogni AOI, salta quelli invariati
    limen build-graph --aoi it-calabria --force

È lo stesso passo ``flow_graph`` di ``bootstrap_static_for_aoi``, con la stessa
impronta (quella del DTM) e la stessa riga in ``dataset_versions``: eseguire
uno o l'altro non rifà il lavoro dell'altro. Esiste per costruire il grafo
senza rigirare l'intero bootstrap. Nessuna geometria pesante: una lettura dei
centroidi per AOI e una ``COPY``; l'Italia intera (312.000 celle) sta in un
paio di minuti.
"""

from __future__ import annotations

import argparse
import sys

from limen.core.logging import get_logger
from limen.data.db import lifespan_pool
from limen.data.repos.aoi_repo import list_aoi_ids
from limen.integrations.static_bootstrap import fingerprint
from limen.integrations.static_bootstrap.orchestrator import compute_flow_graph_for_aoi

log = get_logger(__name__)

STEP = "flow_graph"


def build_subparser(top: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = top.add_parser(
        "build-graph",
        help="grafo di drenaggio per cella dal DTM, idempotente come il bootstrap (#831)",
    )
    p.add_argument("--aoi", action="append", default=None, help="AOI (ripetibile); default tutti")
    p.add_argument("--force", action="store_true", help="ricostruisci anche se invariato")


async def build_for_aoi(aoi_id: str, *, force: bool) -> fingerprint.StepGate:
    """Il passo ``flow_graph`` per un AOI, dietro la sua impronta."""
    from limen.integrations.dem.sync_job import DEM_RASTER_ENV

    gate = await fingerprint.StepGate.create(aoi_id, force=force)
    dem_fp = fingerprint.of_env_file(DEM_RASTER_ENV)
    if await gate.needs(STEP, dem_fp):
        edges = await compute_flow_graph_for_aoi(aoi_id)
        await gate.done(STEP, edges=edges)
    return gate


async def run(args: argparse.Namespace) -> int:
    async with lifespan_pool():
        known = await list_aoi_ids()
        aois = args.aoi or known
        unknown = sorted(set(aois) - set(known))
        if unknown:
            log.error("build_graph.aoi_unknown", aoi=unknown)
            return 2
        for aoi_id in aois:
            gate = await build_for_aoi(aoi_id, force=args.force)
            sys.stdout.write(f"[build-graph] {gate.summary()}\n")
    return 0
