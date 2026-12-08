"""Le celle del laboratorio di suscettibilità (#824), in sola lettura.

Una riga per cella di un'AOI con i fattori statici: centroide in EPSG:3035
(i blocchi della validazione incrociata sono in metri), i valori che leggono
S e FR, il comune (per l'affidabilità IFFI) e la verità: la cella tocca una
frana IFFI, poligono, linea o punto (PIFF).
"""

from __future__ import annotations

from dataclasses import dataclass

from limen.core.susceptibility_lab import NUMERIC_COLUMNS, TEXT_COLUMNS
from limen.data.db import acquire

#: Su una regione grande la verità per cella esce dal timeout di default del pool.
_TIMEOUT_S = 1800.0

#: ``susc_ispra`` non è una colonna di cell_static_factors: viene dalla
#: tabella ``susceptibility``, come in ``limen calibrate``.
_FROM_SUSCEPTIBILITY = "susc_ispra"


@dataclass(frozen=True, slots=True)
class LabRow:
    cell_id: str
    x: float
    y: float
    landslide: bool
    istat_code: str | None
    values: dict[str, float | str | None]


def _select() -> str:
    numeric = [
        "s.score::float8 AS susc_ispra" if c == _FROM_SUSCEPTIBILITY else f"f.{c}::float8 AS {c}"
        for c in NUMERIC_COLUMNS
    ]
    text = [f"f.{c}::text AS {c}" for c in TEXT_COLUMNS]
    # I nomi vengono dalle tuple del modulo, non da un input: niente testo esterno.
    return f"""
        SELECT g.id AS cell_id,
               ST_X(ST_Transform(g.centroid, 3035)) AS x,
               ST_Y(ST_Transform(g.centroid, 3035)) AS y,
               {", ".join(numeric + text)},
               cc.istat_code,
               EXISTS (
                   SELECT 1 FROM iffi_landslides i
                    WHERE i.geom && g.geom AND ST_Intersects(i.geom, g.geom)
               ) AS landslide
          FROM grid_cells g
          JOIN cell_static_factors f ON f.cell_id = g.id
          LEFT JOIN susceptibility s ON s.cell_id = g.id
          LEFT JOIN cell_comune cc ON cc.cell_id = g.id
         WHERE g.aoi_id = $1
         ORDER BY g.id
    """


async def cells(aoi_id: str) -> list[LabRow]:
    """Le celle di ``aoi_id`` che hanno una riga in ``cell_static_factors``."""
    async with acquire() as conn:
        rows = await conn.fetch(_select(), aoi_id, timeout=_TIMEOUT_S)
    out: list[LabRow] = []
    for r in rows:
        values: dict[str, float | str | None] = {}
        for c in NUMERIC_COLUMNS:
            values[c] = None if r[c] is None else float(r[c])
        for c in TEXT_COLUMNS:
            values[c] = None if r[c] is None else str(r[c])
        out.append(
            LabRow(
                cell_id=str(r["cell_id"]),
                x=float(r["x"]),
                y=float(r["y"]),
                landslide=bool(r["landslide"]),
                istat_code=None if r["istat_code"] is None else str(r["istat_code"]),
                values=values,
            )
        )
    return out


__all__ = ["LabRow", "cells"]
