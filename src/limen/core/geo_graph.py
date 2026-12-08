"""Il grafo di drenaggio fra le celle della griglia, e i segnali a monte (#831).

Puro: niente database. Le celle arrivano con indici di riga e colonna, centroide
in EPSG:3035 (metri) e in EPSG:4326, e quota; escono un arco per cella verso la
vicina in cui l'acqua scende, lo sbocco, l'area contribuente e il nodo GloFAS.

Il metodo, su una griglia a 1 km:

* **riempimento delle depressioni** (priority-flood con epsilon, Barnes et al.
  2014): a 1 km un fondovalle stretto sparisce nella media della cella, e una
  conca locale spezzerebbe un bacino in cento sbocchi finti. Si parte dalle
  celle di bordo (quelle a cui manca una delle otto vicine: confine dell'AOI,
  costa, una vicina senza quota) e si alza ogni cella almeno di ``EPSILON_M``
  sopra quella da cui la si raggiunge, così ogni cella non di bordo ha una
  vicina strettamente più bassa e il grafo è aciclico per costruzione;
* **discesa più ripida (D8)** sulla superficie riempita: la pendenza è il
  dislivello diviso la distanza fra centroidi in EPSG:3035, quindi la diagonale
  pesa per quello che è.

I limiti, detti: dentro l'AOI e non oltre (come ``quota_sul_fondo_m``), un
fiume che entra da un'altra regione non porta il suo bacino; una cella senza
quota non ha archi. Il grafo è statico: dipende solo dal DTM.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

#: Di quanto il riempimento alza una cella sopra quella da cui la raggiunge:
#: abbastanza da rompere i piani, troppo poco per spostare una pendenza vera
#: (un centimetro su un chilometro è lo 0,001 %).
EPSILON_M = 0.01

#: La versione della *formula* del grafo: incrementarla insieme a
#: ``STEP_VERSION["flow_graph"]`` quando cambia il metodo.
GRAPH_VERSION = 1

_VICINE = tuple((dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1) if (dr, dc) != (0, 0))


@dataclass(frozen=True, slots=True)
class GraphCell:
    """Una cella in ingresso: identità, posizione sulla griglia e quota."""

    cell_id: str
    row: int
    col: int
    x: float
    y: float
    lon: float
    lat: float
    elevation_m: float | None


@dataclass(frozen=True, slots=True)
class FlowEdge:
    """Una cella in uscita: dove drena, quanto scende, quanto raccoglie."""

    cell_id: str
    downstream_cell_id: str | None
    outlet_cell_id: str
    drop_m: float | None
    distance_m: float | None
    flow_length_m: float
    upstream_cells: int
    node_lon: float
    node_lat: float
    node_channel: bool


def snap_node(lon: float, lat: float, spacing: float) -> tuple[float, float]:
    """Il nodo del reticolo globale a ``spacing`` gradi più vicino.

    Lo stesso di ``build_snapped_nodes`` + ``nearest_node`` su un reticolo
    regolare, arrotondato a quattro decimali come le chiavi NUMERIC(9,4).
    """
    return (
        round(round(lon / spacing) * spacing, 4),
        round(round(lat / spacing) * spacing, 4),
    )


def fill_depressions(cells: Iterable[GraphCell]) -> dict[str, float]:
    """La quota riempita di ogni cella con quota (priority-flood con epsilon)."""
    per_pos = {(c.row, c.col): c for c in cells if c.elevation_m is not None}
    filled: dict[str, float] = {}
    heap: list[tuple[float, int, str, int, int]] = []
    ordine = 0
    for (r, c), cella in per_pos.items():
        if any((r + dr, c + dc) not in per_pos for dr, dc in _VICINE):
            assert cella.elevation_m is not None
            filled[cella.cell_id] = cella.elevation_m
            heapq.heappush(heap, (cella.elevation_m, ordine, cella.cell_id, r, c))
            ordine += 1
    while heap:
        quota, _, _, r, c = heapq.heappop(heap)
        for dr, dc in _VICINE:
            vicina = per_pos.get((r + dr, c + dc))
            if vicina is None or vicina.cell_id in filled:
                continue
            assert vicina.elevation_m is not None
            q = max(vicina.elevation_m, quota + EPSILON_M)
            filled[vicina.cell_id] = q
            heapq.heappush(heap, (q, ordine, vicina.cell_id, r + dr, c + dc))
            ordine += 1
    return filled


def topological_order(downstream: Mapping[str, str | None]) -> list[str]:
    """Le celle da monte a valle: ognuna prima di quella in cui drena.

    Kahn sul grafo ``cella → valle``; una cella che non compare in nessun
    ordine starebbe su un ciclo, che il riempimento esclude — se capita è un
    errore di costruzione, e si dice.
    """
    entranti: dict[str, int] = dict.fromkeys(downstream, 0)
    for valle in downstream.values():
        if valle is not None:
            entranti[valle] = entranti.get(valle, 0) + 1
    coda = [c for c, n in entranti.items() if n == 0]
    ordine: list[str] = []
    while coda:
        cella = coda.pop()
        ordine.append(cella)
        valle = downstream.get(cella)
        if valle is None:
            continue
        entranti[valle] -= 1
        if entranti[valle] == 0:
            coda.append(valle)
    if len(ordine) != len(entranti):
        raise ValueError("il grafo di drenaggio ha un ciclo")
    return ordine


def build_flow_graph(cells: Iterable[GraphCell], *, node_spacing: float) -> list[FlowEdge]:
    """Un arco per cella con quota; le celle senza quota restano fuori."""
    tutte = list(cells)
    filled = fill_depressions(tutte)
    per_pos = {(c.row, c.col): c for c in tutte if c.cell_id in filled}
    per_id = {c.cell_id: c for c in per_pos.values()}

    downstream: dict[str, str | None] = {}
    for (r, c), cella in per_pos.items():
        qa = filled[cella.cell_id]
        meglio: GraphCell | None = None
        pendenza_max = 0.0
        for dr, dc in _VICINE:
            vicina = per_pos.get((r + dr, c + dc))
            if vicina is None:
                continue
            dislivello = qa - filled[vicina.cell_id]
            if dislivello <= 0:
                continue
            pendenza = dislivello / _distanza(cella, vicina)
            if pendenza > pendenza_max:
                meglio, pendenza_max = vicina, pendenza
        downstream[cella.cell_id] = None if meglio is None else meglio.cell_id

    ordine = topological_order(downstream)
    a_monte = dict.fromkeys(ordine, 0)
    for cella_id in ordine:
        valle = downstream[cella_id]
        if valle is not None:
            a_monte[valle] += a_monte[cella_id] + 1

    sbocco: dict[str, str] = {}
    lunghezza: dict[str, float] = {}
    for cella_id in reversed(ordine):
        valle = downstream[cella_id]
        if valle is None:
            sbocco[cella_id], lunghezza[cella_id] = cella_id, 0.0
        else:
            sbocco[cella_id] = sbocco[valle]
            lunghezza[cella_id] = lunghezza[valle] + _distanza(per_id[cella_id], per_id[valle])

    nodi = {cid: snap_node(c.lon, c.lat, node_spacing) for cid, c in per_id.items()}
    canale: dict[tuple[float, float], str] = {}
    for cid in sorted(per_id):
        attuale = canale.get(nodi[cid])
        if attuale is None or a_monte[cid] > a_monte[attuale]:
            canale[nodi[cid]] = cid
    canali = set(canale.values())

    archi: list[FlowEdge] = []
    for cid in sorted(per_id):
        cella = per_id[cid]
        valle = downstream[cid]
        sotto = None if valle is None else per_id[valle]
        assert cella.elevation_m is not None
        archi.append(
            FlowEdge(
                cell_id=cid,
                downstream_cell_id=valle,
                outlet_cell_id=sbocco[cid],
                drop_m=(
                    None
                    if sotto is None or sotto.elevation_m is None
                    else cella.elevation_m - sotto.elevation_m
                ),
                distance_m=None if sotto is None else _distanza(cella, sotto),
                flow_length_m=lunghezza[cid],
                upstream_cells=a_monte[cid],
                node_lon=nodi[cid][0],
                node_lat=nodi[cid][1],
                node_channel=cid in canali,
            )
        )
    return archi


@dataclass(frozen=True, slots=True)
class UpstreamSignal:
    """Il segnale delle celle strettamente a monte con un valore."""

    count: int
    max: float | None
    mean: float | None


def upstream_signal(
    downstream: Mapping[str, str | None], values: Mapping[str, float]
) -> dict[str, UpstreamSignal]:
    """Massimo e media di ``values`` sulle celle strettamente a monte di ognuna.

    Un solo passaggio da monte a valle: ogni cella passa a quella sotto la
    somma, il conteggio e il massimo suoi e del suo monte. Una cella senza
    valore non entra nei conti ma il suo monte sì (l'acqua passa anche da una
    cella non misurata); senza nulla a monte il segnale è ``None``, non zero.
    """
    somma = dict.fromkeys(downstream, 0.0)
    conta = dict.fromkeys(downstream, 0)
    massimo: dict[str, float | None] = dict.fromkeys(downstream)
    for cella in topological_order(downstream):
        valle = downstream[cella]
        if valle is None:
            continue
        s, n, m = somma[cella], conta[cella], massimo[cella]
        proprio = values.get(cella)
        if proprio is not None:
            s, n = s + proprio, n + 1
            m = proprio if m is None else max(m, proprio)
        somma[valle] += s
        conta[valle] += n
        mv = massimo[valle]
        massimo[valle] = m if mv is None else (mv if m is None else max(mv, m))
    return {
        c: UpstreamSignal(
            count=conta[c],
            max=massimo[c],
            mean=somma[c] / conta[c] if conta[c] else None,
        )
        for c in downstream
    }


def _distanza(a: GraphCell, b: GraphCell) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


__all__ = [
    "EPSILON_M",
    "GRAPH_VERSION",
    "FlowEdge",
    "GraphCell",
    "UpstreamSignal",
    "build_flow_graph",
    "fill_depressions",
    "snap_node",
    "topological_order",
    "upstream_signal",
]
