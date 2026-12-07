"""Le ultime corse previsionali di un comune o di una cella, dallo storico.

`latest_forecast` tiene solo la corsa corrente: per confrontarla con le
precedenti serve lo storico, `risk_assessments` con `horizon` «+Hh», dove
`computed_at` è l'ora in cui la corsa ha scritto la riga.

Due cose che chi mostra il confronto deve dire, perché vengono dai dati:

* se la corsa è girata lo dice il **registro dello scheduler** (`job_runs`,
  una riga per pericolo con `scope` = pericolo), non le righe: lo storico
  tiene solo le celle da Moderato in su, e dal 5/12 la frana v1.1 lascia
  spesso una corsa riuscita senza nessuna riga. Ogni fascia ha uno `state`:
  ``rows`` (riuscita, con celle da Moderato in su in Italia), ``empty``
  (riuscita, nessuna: sotto Moderato ovunque), ``failed`` (fallita),
  ``missing`` (nessuna traccia). Una fascia senza riga nel registro ma con
  righe nello storico è ``rows``: il registro può mancare, le righe no;
* in una corsa ``rows`` una scadenza senza righe del comune vuol dire
  «sotto Moderato, o non misurata sotto Moderato» — le celle non misurate
  sotto soglia non vanno nello storico. Mai «Basso»: per questo il passo ha
  `stored` e non un punteggio inventato.

Ogni lettura dello storico è filtrata per data: la tabella è partizionata
per giorno UTC.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from limen.data.db import acquire

#: Quante fasce indietro si cercano le corse: due giorni con quattro corse
#: al giorno, abbastanza per trovare la corsa di ieri alla stessa ora — la
#: sola che ha scadenze nello stesso momento di quella di oggi.
_FASCE_CERCATE = 8

#: Per ogni fascia: la prima riga scritta nello storico, e l'ultima riga del
#: registro dello scheduler per quel pericolo. I limiti costanti ($5, $6)
#: servono al pianificatore per scartare le partizioni prima di eseguire.
_CORSE_SQL = """
SELECT s.start AS slot,
       s.stop,
       (SELECT min(ra.computed_at)
        FROM risk_assessments ra
        WHERE ra.hazard_type = $1::hazard_type
          AND ra.horizon = ANY($4::text[])
          AND ra.computed_at >= s.start
          AND ra.computed_at < s.stop
          AND ra.computed_at >= $5
          AND ra.computed_at < $6) AS first_row_at,
       jr.status AS job_status,
       jr.started_at AS job_started_at
FROM unnest($2::timestamptz[], $3::timestamptz[]) AS s(start, stop)
LEFT JOIN LATERAL (
    SELECT status, started_at
    FROM job_runs
    WHERE job_id = $7
      AND scope = $8::text
      AND started_at >= s.start
      AND started_at < s.stop
    ORDER BY started_at DESC
    LIMIT 1
) jr ON true
"""

_RIGHE_COMUNE_SQL = """
SELECT ra.computed_at, ra.horizon, ra.score, ra.class, ra.measured
FROM cell_comune_tutte cc
JOIN risk_assessments ra ON ra.cell_id = cc.cell_id
WHERE cc.istat_code = $1
  AND ra.hazard_type = $2::hazard_type
  AND ra.horizon = ANY($3::text[])
  AND ra.computed_at >= $4
  AND ra.computed_at < $5
"""

_RIGHE_CELLA_SQL = """
SELECT ra.computed_at, ra.horizon, ra.score, ra.class, ra.measured
FROM risk_assessments ra
WHERE ra.cell_id = $1
  AND ra.hazard_type = $2::hazard_type
  AND ra.horizon = ANY($3::text[])
  AND ra.computed_at >= $4
  AND ra.computed_at < $5
"""


def fasce(
    adesso: datetime, ore_utc: list[int], minuto: int, quante: int
) -> list[tuple[datetime, datetime]]:
    """Pure: le ultime `quante` fasce delle corse, dalla più recente.

    Una fascia va dall'ora programmata di una corsa a quella della successiva;
    la più recente si chiude adesso. `adesso` è in UTC, come le ore.
    """
    ore = sorted(set(ore_utc))
    inizi: list[datetime] = []
    giorno = adesso.replace(hour=0, minute=0, second=0, microsecond=0)
    while len(inizi) < quante:
        for h in reversed(ore):
            t = giorno.replace(hour=h, minute=minuto)
            if t <= adesso and len(inizi) < quante:
                inizi.append(t)
        giorno -= timedelta(days=1)
    fini = [adesso, *inizi[:-1]]
    return list(zip(inizi, fini, strict=True))


def stato_fascia(
    job_status: str | None, job_started_at: datetime | None, first_row_at: datetime | None
) -> tuple[str, datetime | None] | None:
    """Pure: lo stato di una fascia e quando la corsa è partita.

    ``None`` per una corsa ancora in corso: non ha un esito da mostrare.
    """
    if job_status == "ok":
        return ("rows" if first_row_at is not None else "empty"), job_started_at
    if job_status == "error":
        return "failed", job_started_at
    if job_status is not None:
        return None
    if first_row_at is not None:
        return "rows", first_row_at
    return "missing", None


def componi_corse(
    corse: list[dict[str, Any]],
    righe: list[dict[str, Any]],
    orizzonti: tuple[int, ...],
) -> list[dict[str, Any]]:
    """Pure: le corse con le loro scadenze, la cella peggiore per scadenza.

    `corse` dalla più recente, ognuna con `slot`, `stop`, `issued_at` e
    `state`. Il momento di validità è la fascia più l'orizzonte: lo stesso
    per tutta la corsa, così due corse si confrontano sullo stesso istante.
    Una riga non misurata non entra nel massimo; una scadenza con sole righe
    così è «non misurata». Una corsa fallita o mancante non ha scadenze: le
    righe parziali di una corsa fallita non si confrontano.
    """
    out: list[dict[str, Any]] = []
    for c in corse:
        fascia: datetime = c["slot"]
        emessa: datetime | None = c["issued_at"]
        passi: list[dict[str, Any]] = []
        if c["state"] in ("rows", "empty"):
            mie = [r for r in righe if fascia <= r["computed_at"] < c["stop"]]
            for h in orizzonti:
                qui = [r for r in mie if r["horizon"] == f"+{h}h"]
                misurate = [r for r in qui if r["measured"] is not False]
                peggiore = max(misurate, key=lambda r: float(r["score"]), default=None)
                passi.append(
                    {
                        "horizon_h": h,
                        "valid_at": (fascia + timedelta(hours=h)).isoformat(),
                        "stored": bool(qui),
                        "measured": not qui or bool(misurate),
                        "score": None if peggiore is None else round(float(peggiore["score"]), 3),
                        "level": None if peggiore is None else str(peggiore["class"]),
                    }
                )
        out.append(
            {
                "slot": fascia.isoformat(),
                "issued_at": None if emessa is None else emessa.isoformat(),
                "state": c["state"],
                "steps": passi,
            }
        )
    return out


async def forecast_runs(
    *,
    hazard: str,
    ore_utc: list[int],
    minuto: int,
    adesso: datetime,
    istat_code: str | None = None,
    cell_id: str | None = None,
) -> dict[str, Any]:
    """Le corse archiviate nelle ultime fasce, per un comune (`istat_code`)
    o una cella (`cell_id`), dalla più recente."""
    from limen.agents.workflows.forecast_history import FORECAST_HORIZONS
    from limen.api.jobs.ids import JOB_FORECAST_HISTORY

    etichette = [f"+{h}h" for h in FORECAST_HORIZONS]
    tutte = fasce(adesso, ore_utc, minuto, _FASCE_CERCATE)
    inizio = tutte[-1][0]
    async with acquire() as conn:
        trovate = await conn.fetch(
            _CORSE_SQL,
            hazard,
            [a for a, _ in tutte],
            [b for _, b in tutte],
            etichette,
            inizio,
            adesso,
            JOB_FORECAST_HISTORY,
            hazard,
        )
        if istat_code is not None:
            righe = await conn.fetch(
                _RIGHE_COMUNE_SQL, istat_code, hazard, etichette, inizio, adesso
            )
        else:
            righe = await conn.fetch(_RIGHE_CELLA_SQL, cell_id, hazard, etichette, inizio, adesso)
    corse: list[dict[str, Any]] = []
    for r in sorted(trovate, key=lambda r: r["slot"], reverse=True):
        esito = stato_fascia(r["job_status"], r["job_started_at"], r["first_row_at"])
        if esito is not None:
            stato, emessa = esito
            corse.append(
                {"slot": r["slot"], "stop": r["stop"], "issued_at": emessa, "state": stato}
            )
    return {
        "hazard": hazard,
        "stored_from": "Moderate",
        "horizons": list(FORECAST_HORIZONS),
        "runs": componi_corse(corse, [dict(r) for r in righe], FORECAST_HORIZONS),
    }
