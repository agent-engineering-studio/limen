"""Le ultime corse previsionali di un comune o di una cella, dallo storico.

`latest_forecast` tiene solo la corsa corrente: per confrontarla con le
precedenti serve lo storico, `risk_assessments` con `horizon` «+Hh», dove
`computed_at` è l'ora in cui la corsa ha scritto la riga.

Due limiti che chi mostra il confronto deve dire, perché vengono dai dati:

* lo storico tiene **solo le celle da Moderato in su** (`cells_to_persist`).
  Una scadenza senza righe vuol dire «sotto Moderato, o non archiviata», mai
  «Basso»: per questo il passo ha `stored` e non un punteggio inventato;
* una corsa si riconosce dalla sua fascia oraria (le ore di
  `SCHEDULER__FORECAST_CELLS_HOURS_UTC`), e una fascia senza nessuna riga del
  pericolo in tutta Italia non è una corsa: o non è girata, o non ha dato
  nulla da Moderato in su. Non si distinguono, e non si mostra.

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

#: La prima riga scritta in ogni fascia, per pericolo: dice se la corsa c'è
#: e quando è partita davvero. I limiti costanti ($5, $6) servono al
#: pianificatore per scartare le partizioni prima di eseguire.
_CORSE_SQL = """
SELECT s.start AS slot,
       (SELECT min(ra.computed_at)
        FROM risk_assessments ra
        WHERE ra.hazard_type = $1::hazard_type
          AND ra.horizon = ANY($4::text[])
          AND ra.computed_at >= s.start
          AND ra.computed_at < s.stop
          AND ra.computed_at >= $5
          AND ra.computed_at < $6) AS issued_at
FROM unnest($2::timestamptz[], $3::timestamptz[]) AS s(start, stop)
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


def componi_corse(
    corse: list[tuple[datetime, datetime]],
    righe: list[dict[str, Any]],
    orizzonti: tuple[int, ...],
) -> list[dict[str, Any]]:
    """Pure: le corse con le loro scadenze, la cella peggiore per scadenza.

    `corse` è `(fascia, prima riga scritta)`, dalla più recente. Il momento
    di validità è la fascia più l'orizzonte: lo stesso per tutta la corsa,
    così due corse si confrontano sullo stesso istante. Una riga non misurata
    non entra nel massimo; una scadenza con sole righe così è «non misurata».
    """
    out: list[dict[str, Any]] = []
    for i, (fascia, emessa) in enumerate(corse):
        fine = corse[i - 1][0] if i > 0 else None
        mie = [
            r
            for r in righe
            if r["computed_at"] >= fascia and (fine is None or r["computed_at"] < fine)
        ]
        passi = []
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
        out.append({"slot": fascia.isoformat(), "issued_at": emessa.isoformat(), "steps": passi})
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
        )
        if istat_code is not None:
            righe = await conn.fetch(
                _RIGHE_COMUNE_SQL, istat_code, hazard, etichette, inizio, adesso
            )
        else:
            righe = await conn.fetch(_RIGHE_CELLA_SQL, cell_id, hazard, etichette, inizio, adesso)
    corse = sorted(
        ((r["slot"], r["issued_at"]) for r in trovate if r["issued_at"] is not None),
        reverse=True,
    )
    return {
        "hazard": hazard,
        "stored_from": "Moderate",
        "horizons": list(FORECAST_HORIZONS),
        "runs": componi_corse(corse, [dict(r) for r in righe], FORECAST_HORIZONS),
    }
