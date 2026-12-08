"""La verità della skill della pioggia: cumulate «Merging» sui nodi a 0,25° (#827).

La pioggia di 24 ore che finisce a ``T`` è la somma degli otto blocchi CUM3
dell'archivio locale (``RADAR_ARCHIVE__CARTELLA``) che finiscono a ``T``,
``T-3 h``, …, ``T-21 h``. Su ogni blocco, gli stessi controlli dell'alluvione:

* ``frame_quality`` contro il blocco precedente (``RainGrid.check`` con
  ``max_step``, poi il record italiano della finestra, ``record_ceiling``);
* un blocco **rifiutato** è un buco: qui non lo sostituisce il blocco prima,
  come fa la previsione quando cerca il fotogramma da usare, perché due
  blocchi CUM3 non si sovrappongono e quello prima è un'altra pioggia.

La verità di un nodo è la media dei pixel validi nel suo riquadro (la
previsione è quella di una cella da 25 km), e solo se i pixel validi sono
almeno ``min_valid_share``. Un nodo con anche un solo blocco non misurato non
ha la finestra: mancante, mai zero.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
from dpc_radar import DpcRadarError, RainGrid
from rasterio.errors import RasterioError

from limen.integrations.dpc.client import frame_quality

Node = tuple[float, float]
#: Legge un fotogramma dell'archivio: ``MergingArchive.leggi``.
FrameReader = Callable[[str, datetime], RainGrid | None]

PRODUCT = "CUM3"
BLOCK_HOURS = 3


@dataclass
class QualityCounts:
    blocks: int = 0
    missing: int = 0
    rejected: int = 0
    pixels_masked: int = 0
    beyond_record: int = 0
    verdicts: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "blocks": self.blocks,
            "missing": self.missing,
            "rejected": self.rejected,
            "pixels_masked": self.pixels_masked,
            "beyond_record": self.beyond_record,
            "verdicts": dict(sorted(self.verdicts.items())),
        }


def box_means(
    grid: RainGrid, nodes: Sequence[Node], *, half_deg: float, min_valid_share: float
) -> list[float | None]:
    """La media dei pixel validi nel riquadro di ogni nodo; ``None`` se sono pochi."""
    out: list[float | None] = []
    for lon, lat in nodes:
        try:
            tile = grid.crop((lon - half_deg, lat - half_deg, lon + half_deg, lat + half_deg)).data
        except (DpcRadarError, ValueError, RasterioError):
            out.append(None)
            continue
        valid = np.isfinite(tile)
        if tile.size == 0 or valid.sum() < min_valid_share * tile.size:
            out.append(None)
            continue
        out.append(float(tile[valid].mean()))
    return out


def checked_block(
    grid: RainGrid | None, previous: RainGrid | None, *, max_step: float, counts: QualityCounts
) -> RainGrid | None:
    """Il blocco da usare, o ``None`` se manca o il controllo lo rifiuta."""
    counts.blocks += 1
    if grid is None:
        counts.missing += 1
        return None
    q = frame_quality(grid, previous, max_step=max_step)
    if q.verdict is not None:
        counts.verdicts[q.verdict] = counts.verdicts.get(q.verdict, 0) + 1
    counts.beyond_record += q.beyond_record
    if q.verdict == "rejected":
        counts.rejected += 1
        return None
    if q.verdict == "pixels_masked":
        counts.pixels_masked += q.jumps
    return q.grid


def block_ends(window_end: datetime, hours: int) -> list[datetime]:
    return [window_end - timedelta(hours=k) for k in range(0, hours, BLOCK_HOURS)]


def merging_windows(
    read: FrameReader,
    nodes: Sequence[Node],
    window_ends: Sequence[datetime],
    *,
    hours: int,
    max_step: float,
    half_deg: float,
    min_valid_share: float,
) -> tuple[dict[datetime, list[float | None]], QualityCounts]:
    """Per ogni fine finestra, la pioggia di ``hours`` ore su ogni nodo.

    Ogni blocco si legge e si controlla una volta sola, anche se due finestre
    lo condividono.
    """
    counts = QualityCounts()
    per_block: dict[datetime, list[float | None]] = {}

    def block(t: datetime) -> list[float | None]:
        if t not in per_block:
            grid = checked_block(
                read(PRODUCT, t),
                read(PRODUCT, t - timedelta(hours=BLOCK_HOURS)),
                max_step=max_step,
                counts=counts,
            )
            per_block[t] = (
                [None] * len(nodes)
                if grid is None
                else box_means(grid, nodes, half_deg=half_deg, min_valid_share=min_valid_share)
            )
        return per_block[t]

    out: dict[datetime, list[float | None]] = {}
    for end in window_ends:
        blocks = [block(t) for t in block_ends(end, hours)]
        values: list[float | None] = []
        for k in range(len(nodes)):
            parts = [b[k] for b in blocks]
            values.append(
                None if any(v is None for v in parts) else sum(max(v or 0.0, 0.0) for v in parts)
            )
        out[end] = values
    return out, counts
