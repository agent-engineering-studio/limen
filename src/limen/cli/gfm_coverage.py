"""``limen gfm-coverage`` — che cosa vede Copernicus GFM sui casi EMS (#1071).

Legge lo snapshot dei metadati dal pacchetto e scrive la tabella in
``LIMEN_REPORTS_DIR``, senza rete né database. Con ``LIMEN_GFM_SAMPLE_DIR`` (la
cartella delle finestre raster) riconta i pixel e si ferma se non tornano. Il
risultato riguarda solo l'uso di GFM come riferimento osservativo: nessun
punteggio, nessuna allerta.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

from limen.cli import provenienza
from limen.core import copertura_gfm as gfm
from limen.core.logging import get_logger

log = get_logger(__name__)

REPORTS_DIR = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))
SAMPLE_DIR = os.getenv("LIMEN_GFM_SAMPLE_DIR", "")


def _ore(t: timedelta | None, *, segno: bool = False) -> str:
    if t is None:
        return "—"
    ore = round(t / timedelta(hours=1), 1) + 0.0
    return f"{ore:{'+' if segno and ore else ''}.1f}".replace(".", ",") + " h"


def _percento(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.0f}%"


def _leggi(cartella: Path, r: gfm.Raster) -> tuple[Any, Any, Any]:
    import rasterio

    percorso = cartella / r.file
    if hashlib.sha256(percorso.read_bytes()).hexdigest() != r.sha256:
        raise RuntimeError(f"{r.file}: il file non è quello dello snapshot")
    with rasterio.open(percorso) as d:
        return d.read(1), d.transform, d.crs


def riconta(
    prodotto: gfm.Prodotto, finestre: Sequence[gfm.FinestraItem], cartella: Path
) -> tuple[int, int, int, int, int]:
    """I pixel di un perimetro rifatti dai raster, dopo averne verificato le impronte."""
    import shapely
    from pyproj import Transformer
    from rasterio.features import geometry_mask

    # Le scene della stessa tessera hanno la stessa griglia: si uniscono pixel per pixel.
    griglie: dict[tuple[Any, ...], list[Any]] = defaultdict(list)
    for f in finestre:
        piena, trasformata, crs = _leggi(cartella, f.piena)
        esclusione, acqua = (_leggi(cartella, r)[0] for r in (f.esclusione, f.acqua))
        chiave = (tuple(trasformata), piena.shape, crs.to_wkt())
        griglie[chiave].append((piena, esclusione, acqua, trasformata, crs))
    totali = (0, 0, 0, 0, 0)
    for pezzi in griglie.values():
        forma, trasformata, crs = pezzi[0][0].shape, pezzi[0][3], pezzi[0][4]
        a_griglia = Transformer.from_crs(4326, crs, always_xy=True)
        perimetro = shapely.transform(
            shapely.from_wkt(prodotto.perimetro), a_griglia.transform, interleaved=False
        )
        dentro = geometry_mask([perimetro], forma, trasformata, invert=True)
        a, b, c, d, e = gfm.conta([(p, x, w) for p, x, w, _, _ in pezzi], dentro)
        totali = (totali[0] + a, totali[1] + b, totali[2] + c, totali[3] + d, totali[4] + e)
    return totali


def verifica_campione(s: gfm.Snapshot, cartella: Path) -> int:
    """Quante misure sono state rifatte uguali; una diversa ferma il comando."""
    fatte = 0
    for e in s.eventi:
        for p in e.prodotti:
            if (m := p.misura) is None:
                continue
            trovati = riconta(p, m.finestre, cartella)
            if trovati != (m.pixel, m.visti, m.osservabili, m.permanente, m.allagati):
                raise RuntimeError(f"{e.codice} {p.nome}: pixel diversi {trovati}")
            fatte += 1
    return fatte


def testo(s: gfm.Snapshot, righe: list[gfm.Riga], rifatte: int | None) -> str:
    per_evento = {
        e.codice: gfm.esito_evento([r for r in righe if r.evento == e.codice]) for e in s.eventi
    }
    finale = gfm.esito([v[0] for v in per_evento.values()])
    r = [
        "# Che cosa vede Copernicus GFM sui casi EMS",
        "",
        f"Esito complessivo: **{finale}**. Vale evento per evento, e un GO vuol dire solo che GFM "
        "si può usare lì come riferimento osservativo, per le coppie indicate sotto. Non è una "
        "misura di accuratezza e non cambia nessun punteggio.",
        "",
        "| Evento | Esito | Perché |",
        "|---|---|---|",
        *(
            f"| {e.codice}, {e.luogo} | **{per_evento[e.codice][0]}** | {per_evento[e.codice][1]} |"
            for e in s.eventi
        ),
        "",
        "## Criteri",
        "",
        f"Una coppia è utilizzabile se l'etichetta EMS è un allagamento e viene da un'altra "
        f"immagine, il passaggio è entro {gfm.MAX_SCARTO / timedelta(hours=1):.0f} ore, il "
        f"satellite riprende almeno il {_percento(gfm.MIN_RIPRESA)} del perimetro EMS e GFM può "
        f"giudicarne almeno il {_percento(gfm.MIN_OSSERVABILE)}. Un evento è GO con almeno una "
        "coppia utilizzabile, NO-GO se GFM esclude più di metà di ogni perimetro indipendente. "
        "L'esito complessivo è GO o NO-GO solo se tutti gli eventi concordano.",
        "",
        "Le soglie sono state scelte dopo aver visto tempi, impronte e l'area di Forlì, prima di "
        "misurare le altre; le regole su perimetro, tipo di evento ed esito complessivo dopo una "
        "revisione, a misure note.",
        "",
        "«Osservabile» vuol dire ripreso, non escluso da GFM e non già acqua di norma. Il resto "
        "**non è asciutto**: non si sa.",
        "",
        "## Ogni prodotto EMS",
        "",
        "| Evento | Area | Prodotto EMS | Immagine EMS (UTC) | Passaggio GFM (UTC) | Orbita "
        "| Scarto | Ripresa | Osservabile | Referenza | Usabile |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for x in righe:
        p, q = x.prodotto, x.passaggio
        ems = ", ".join(f"{i.sensore} {i.acquisita:%Y-%m-%d %H:%M}" for i in p.immagini) or "—"
        r.append(
            f"| {x.evento} | {p.area} {p.nome} | {p.tipo} {p.numero} | {ems} "
            + (
                f"| {q.satellite} {q.inizio:%Y-%m-%d %H:%M} | {q.orbita_relativa} "
                f"| {_ore(x.scarto, segno=True)} | {_percento(q.ripresa)} "
                if q
                else "| — | — | — | — "
            )
            + f"| {_percento(x.osservabile)} | {x.referenza} | "
            + ("sì |" if x.esclusa is None else f"no: {x.esclusa} |")
        )
    r += [
        "",
        "## Pixel misurati",
        "",
        "| Evento | Area | Prodotto | km² | Ripresi | Osservabili | Acqua di norma "
        "| Allagato per GFM |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for e in s.eventi:
        for p in e.prodotti:
            if (m := p.misura) is None:
                continue
            allagati = f"{m.allagati * 400 / 1e6:.2f}".replace(".", ",")
            r.append(
                f"| {e.codice} | {p.area} {p.nome} | {p.tipo} {p.numero} "
                f"| {gfm.area_km2(p):.0f} | {_percento(m.visti / m.pixel)} "
                f"| {_percento(m.quota_osservabile)} | {_percento(m.permanente / m.pixel)} "
                f"| {allagati} km² |"
            )
    r += [
        "",
        f"In questa corsa {rifatte} misure sono state rifatte dai raster e tornano identiche."
        if rifatte is not None
        else "In questa corsa i raster non c'erano: i pixel sono quelli scritti nello snapshot.",
        "",
        "## Ritardi",
        "",
        "| Evento | Passaggio GFM (UTC) | Pubblicato dopo | Elaborato il | Versione |",
        "|---|---|---|---|---|",
    ]
    visti: set[tuple[str, int]] = set()
    versioni = {i.id: i.versione for e in s.eventi for sc in e.scene for i in sc.item}
    for x in righe:
        q = x.passaggio
        if q is None or (x.evento, q.orbita) in visti:
            continue
        visti.add((x.evento, q.orbita))
        attesa = _ore(q.ritardo) if q.ritardo else "riprocessamento"
        versione = ", ".join(sorted({versioni[i] for i in q.item}))
        r.append(
            f"| {x.evento} | {q.inizio:%Y-%m-%d %H:%M} | {attesa} "
            f"| {q.elaborato:%Y-%m-%d} | {versione} |"
        )
    r += [
        "",
        "## Limiti",
        "",
        "- Il perimetro EMS è quello del prodotto, non la nuvolosità o il bordo della singola "
        "immagine.",
        "- Il passaggio utile in Romagna è del 22 maggio 2023: vede la piena che resta, "
        "non il picco.",
        "- Il prodotto GFM del 2023 è un riprocessamento: non dice in quanto tempo "
        "sarebbe arrivato allora.",
        "- «Utilizzabile» non vuol dire ricco: dove GFM vede quasi niente acqua (ultima colonna) "
        "il confronto dice poco. Il caso solido è la Romagna.",
        "- Tre eventi non descrivono tutta l'Italia.",
        "- Quanto GFM ed EMS concordino non è misurato qui.",
        "",
        "## Dati",
        "",
        f"Metadati raccolti il {s.raccolto}; condizioni d'uso: {s.condizioni}.",
        "",
        *(f"- {f}" for f in s.fonti),
        "",
        f"{s.attribuzione}.",
        "",
    ]
    return "\n".join(r)


def metriche(s: gfm.Snapshot, righe: list[gfm.Riga]) -> dict[str, object]:
    esiti = [gfm.esito_evento([r for r in righe if r.evento == e.codice])[0] for e in s.eventi]
    return {
        "schema": "gfm-coverage/1",
        "events": len(s.eventi),
        "events_go": esiti.count("GO"),
        "products": len(righe),
        "pairs_usable": sum(1 for r in righe if r.esclusa is None),
        "pairs_same_scene": sum(1 for r in righe if r.referenza == "stessa scena"),
        "outcome": gfm.esito(esiti),
    }


async def run() -> int:
    s = gfm.carica()
    rifatte = verifica_campione(s, Path(SAMPLE_DIR)) if SAMPLE_DIR else None
    righe = gfm.confronta(s)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report = provenienza.scrivi_report(REPORTS_DIR / "gfm_ems.md", testo(s, righe, rifatte))
    numeri = metriche(s, righe)
    report.with_suffix(".metriche.json").write_text(
        json.dumps(numeri, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    log.info("gfm_coverage.done", report=str(report), recounted=rifatte, **numeri)
    return 0
