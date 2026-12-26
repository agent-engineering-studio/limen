"""Quando gira il prossimo calcolo previsionale, e com'è andato l'ultimo.

La previsione è il cuore dell'applicazione e chi la legge deve sapere quanto
è fresca: una previsione a +48 ore calcolata sei ore fa guarda già a +42.
Qui si compongono le tre cose che servono a dirlo — il prossimo scatto, che
lo scheduler pubblica dal worker; l'ultima corsa, da `job_runs`; e se ce n'è
una in corso adesso.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from limen.data.caching.postgres_cache import PostgresCache
from limen.data.db import acquire
from limen.data.repos import job_runs_repo

#: La chiave che il worker scrive a ogni battito (`limen.cli.worker`).
NEXT_FIRE_KEY = "scheduler:next_fire"

#: Le righe per pericolo della corsa previsionale negli ultimi tre giorni —
#: la stessa scadenza di `LAST_RUN_KEY`: una corsa più vecchia non è più
#: quella da mostrare. `scope` è il pericolo (`run_forecast_history_job`);
#: una riga ancora `running` non dice niente dell'esito, e resta fuori.
_REGISTRO_PER_PERICOLO_SQL = """
SELECT scope AS hazard, status, started_at, finished_at,
       (metrics->>'total')::int AS cells,
       metrics->'completed_aois' AS completed,
       (metrics->>'comune_notices')::boolean AS comune_notices
FROM job_runs
WHERE job_id = $1
  AND scope IS NOT NULL
  AND status IN ('ok', 'error')
  AND started_at >= now() - interval '3 days'
ORDER BY started_at DESC
"""

#: Le regioni che hanno una griglia: quante ne deve misurare una corsa intera.
_REGIONI_SQL = """
SELECT count(*) FROM aoi a WHERE EXISTS (SELECT 1 FROM grid_cells g WHERE g.aoi_id = a.id)
"""


def pericoli_scoperti(
    righe: list[dict[str, Any]],
    abilitati: Sequence[str],
    orizzonti: Sequence[int],
    regioni: int,
) -> list[str]:
    """Pure: i pericoli per cui «nessuna riga» non vuol dire «sotto Moderato».

    `righe` dalla più recente. Un pericolo è coperto solo se la sua ultima
    corsa conclusa è riuscita e ha misurato ogni regione a ogni orizzonte (almeno
    una cella: quelle rimaste senza dato le trova `_NON_MISURATI_SQL`):
    una corsa senza meteo finisce «ok» con zero celle, come una calma.
    """
    ultima: dict[str, dict[str, Any]] = {}
    for r in righe:
        ultima.setdefault(str(r["hazard"]), r)

    def coperto(hazard: str) -> bool:
        r = ultima.get(hazard)
        if r is None or r["status"] != "ok" or regioni <= 0:
            return False
        fatte = r.get("completed")
        if isinstance(fatte, str):
            fatte = json.loads(fatte)
        return isinstance(fatte, dict) and all(
            len(set(fatte.get(str(h)) or [])) >= regioni for h in orizzonti
        )

    return [h for h in abilitati if not coperto(h)]


def stato_corse_per_pericolo(righe: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Pure: per pericolo, l'esito dell'ultima corsa conclusa e l'ultima riuscita.

    `righe` dalla più recente. `state` è una di tre risposte:

    * ``rows``: riuscita, con celle da Moderato in su;
    * ``empty``: riuscita, nessuna cella da Moderato in su — lo stato
      previsionale vuoto è il risultato, non un buco;
    * ``failed``: l'ultima corsa conclusa è fallita.

    Un pericolo senza righe nel registro non c'è: la corsa manca.
    """
    out: dict[str, dict[str, Any]] = {}
    for r in righe:
        h = str(r["hazard"])
        stato = out.get(h)
        if stato is None:
            ok = r["status"] == "ok"
            celle = r["cells"]
            stato = out[h] = {
                "state": "failed" if not ok else ("empty" if celle == 0 else "rows"),
                "started_at": r["started_at"].isoformat(),
                "finished_at": r["finished_at"].isoformat() if r["finished_at"] else None,
                "cells": celle,
                "last_ok_at": None,
            }
        if stato["last_ok_at"] is None and r["status"] == "ok":
            stato["last_ok_at"] = r["started_at"].isoformat()
    return out


#: I pericoli con celle previste senza dato: `latest_forecast` le tiene tutte.
_NON_MISURATI_SQL = """
SELECT DISTINCT hazard_type::text AS hazard FROM latest_forecast
WHERE target_at > now() AND measured IS FALSE
"""


def avvisi_per_comune_controllati(
    righe: list[dict[str, Any]], abilitati: Sequence[str], dal: datetime
) -> bool:
    """Pure: ogni pericolo ha una corsa riuscita da `dal` che spediva gli avvisi.

    Una corsa di recupero a mano calcola senza spedire, e con
    ``FORECAST__ENABLED=false`` non spedisce nessuno: «nessun avviso» non
    vorrebbe dire «nessun comune sopra soglia».
    """
    fatti = {
        str(r["hazard"])
        for r in righe
        if r["status"] == "ok" and r.get("comune_notices") and r["started_at"] >= dal
    }
    return bool(abilitati) and fatti.issuperset(abilitati)


async def forecast_schedule(
    job_id: str,
    *,
    interval_hours: int,
    horizon_hours: int,
    cells_job_id: str,
    abilitati: Sequence[str],
    alert_level: str,
) -> dict[str, Any]:
    """Lo stato del calcolo previsionale, pronto da mostrare.

    Sono **due** calcoli, e vanno detti tutti e due. L'allerta previsionale
    per regione gira ogni `interval_hours`; la previsione **per cella** —
    quella che finisce nel grafico dei comuni — gira dentro il job notturno
    (`cells_job_id`), una volta al giorno. Mostrare solo il primo timer
    lascerebbe credere che la curva di un comune si aggiorni ogni sei ore.

    `next_run_at` è ``None`` quando il worker non l'ha pubblicato: worker
    fermo, appena ripartito, o scheduler previsionale spento. È «non lo so»,
    e chi lo mostra deve dirlo invece di indovinare dall'ultima corsa —
    dopo un riavvio quella stima sbaglia di ore.

    `cells.gaps` sono i pericoli senza una previsione intera
    (`pericoli_scoperti`); `notices_checked` dice se il calcolo che spedisce
    gli avvisi è girato: con `alert_level` «cell» è quello per regione, con
    «comune» è la corsa per cella stessa. Senza, «nessun avviso» non si dice.
    """
    try:
        prossimi = await PostgresCache().get_json(NEXT_FIRE_KEY) or {}
    except Exception:
        prossimi = {}
    prossimo = prossimi.get(job_id) if isinstance(prossimi, dict) else None

    corse = await job_runs_repo.recent(job_id, limit=5)
    in_corso = next((r for r in corse if r.status == "running" and r.finished_at is None), None)
    conclusa = next((r for r in corse if r.finished_at is not None), None)

    # L'età vera della previsione per cella: quando è stata scritta l'ultima
    # riga, per pericolo. È ciò che chi guarda il grafico deve sapere — una
    # previsione a +48 ore fatta ieri notte guarda ormai a +30.
    try:
        async with acquire() as conn:
            corse_celle = await conn.fetch(
                "SELECT hazard_type::text AS hazard, max(run_at) AS run_at "
                "FROM latest_forecast GROUP BY 1"
            )
    except Exception:
        corse_celle = []

    # L'ora della corsa per pericolo: quella registrata dalla corsa stessa,
    # che vale anche a zero celle, e in mancanza la riga più recente. Dedurla
    # solo dalle righe confonderebbe «previsto sotto soglia ovunque» con «mai
    # calcolato».
    ultime: dict[str, str] = {str(r["hazard"]): r["run_at"].isoformat() for r in corse_celle}
    try:
        from limen.agents.workflows.forecast_history import LAST_RUN_KEY
        from limen.core.models.hazard import HazardType

        cache = PostgresCache()
        for h in HazardType:
            registrata = await cache.get_json(LAST_RUN_KEY.format(hazard=h.value))
            if isinstance(registrata, dict) and isinstance(registrata.get("run_at"), str):
                ultime[h.value] = max(ultime.get(h.value, ""), registrata["run_at"])
    except Exception:
        pass

    # Il registro dello scheduler, per pericolo: è l'unico che sa se la corsa
    # è girata quando non ha lasciato righe. Dal 5/12 la frana v1.1 tiene
    # quasi ogni cella sotto Moderato, e dedurre la corsa dalle righe diceva
    # «nessuna corsa» di una corsa riuscita.
    try:
        async with acquire() as conn:
            registro = await conn.fetch(_REGISTRO_PER_PERICOLO_SQL, cells_job_id)
            regioni = int(await conn.fetchval(_REGIONI_SQL) or 0)
            senza_dato = {str(r["hazard"]) for r in await conn.fetch(_NON_MISURATI_SQL)}
    except Exception:
        registro, regioni, senza_dato = [], 0, set()
    from limen.agents.workflows.forecast_history import FORECAST_HORIZONS

    righe = [dict(r) for r in registro]
    scoperti = pericoli_scoperti(righe, abilitati, FORECAST_HORIZONS, regioni)
    gaps = [h for h in abilitati if h in scoperti or h in senza_dato]
    dal = datetime.now(UTC) - timedelta(hours=interval_hours * 2)
    if alert_level == "comune":
        avvisi = avvisi_per_comune_controllati(righe, abilitati, dal)
    else:
        avvisi = conclusa is not None and conclusa.status == "ok" and conclusa.started_at >= dal
    per_pericolo = stato_corse_per_pericolo(righe)
    for pericolo, stato in per_pericolo.items():
        if stato["last_ok_at"] is not None:
            ultime[pericolo] = max(ultime.get(pericolo, ""), stato["last_ok_at"])

    return {
        "cells": {
            "next_run_at": prossimi.get(cells_job_id) if isinstance(prossimi, dict) else None,
            "last_run_by_hazard": ultime,
            "runs_by_hazard": per_pericolo,
            "gaps": gaps,
        },
        "notices_checked": avvisi,
        "interval_hours": interval_hours,
        "horizon_hours": horizon_hours,
        "next_run_at": prossimo,
        # Una riga `running` più vecchia di due intervalli è una corsa morta
        # con il worker, non un calcolo in corso: il riavvio la lascia aperta.
        "running_since": (
            in_corso.started_at.isoformat()
            if in_corso is not None
            and (datetime.now(in_corso.started_at.tzinfo) - in_corso.started_at).total_seconds()
            < interval_hours * 2 * 3600
            else None
        ),
        "last_run": (
            None
            if conclusa is None
            else {
                "started_at": conclusa.started_at.isoformat(),
                "finished_at": conclusa.finished_at.isoformat() if conclusa.finished_at else None,
                "status": conclusa.status,
                "duration_s": conclusa.duration_s,
            }
        ),
    }
