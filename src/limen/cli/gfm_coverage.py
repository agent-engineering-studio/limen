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


def riconta(area: gfm.Area, misura: gfm.Misura, cartella: Path) -> tuple[int, int, int, int]:
    """I pixel di un'area rifatti dalle finestre raster, dopo averne verificato le impronte."""
    import rasterio
    import shapely
    from pyproj import Transformer
    from rasterio.features import geometry_mask

    letti: dict[str, Any] = {}
    for f in misura.finestre:
        percorso = cartella / f.file
        if hashlib.sha256(percorso.read_bytes()).hexdigest() != f.sha256:
            raise RuntimeError(f"{f.file}: il file non è quello dello snapshot")
        with rasterio.open(percorso) as d:
            letti[f.file] = (d.read(1), d.transform, d.crs)
    griglie: dict[tuple[Any, ...], list[Any]] = defaultdict(list)
    for nome, (estensione, trasformata, crs) in letti.items():
        if nome.endswith("_ensemble_flood_extent.tif"):
            gemello = nome.replace("_ensemble_flood_extent.tif", "_exclusion_mask.tif")
            chiave = (tuple(trasformata), estensione.shape, crs.to_wkt())
            griglie[chiave].append((estensione, letti[gemello][0], trasformata, crs))
    totali = [0, 0, 0, 0]
    for pezzi in griglie.values():
        forma, trasformata, crs = pezzi[0][0].shape, pezzi[0][2], pezzi[0][3]
        a_griglia = Transformer.from_crs(4326, crs, always_xy=True)
        perimetro = shapely.transform(
            shapely.from_wkt(area.perimetro), a_griglia.transform, interleaved=False
        )
        dentro = geometry_mask([perimetro], forma, trasformata, invert=True)
        for i, n in enumerate(gfm.conta([(e, x) for e, x, _, _ in pezzi], dentro)):
            totali[i] += n
    return totali[0], totali[1], totali[2], totali[3]


def verifica_campione(s: gfm.Snapshot, cartella: Path) -> int:
    """Quante misure sono state rifatte uguali; una diversa ferma il comando."""
    fatte = 0
    for e in s.eventi:
        for a in e.aree:
            for m in a.misure:
                trovati = riconta(a, m, cartella)
                if trovati != (m.pixel, m.visti, m.osservabili, m.piena):
                    raise RuntimeError(f"{e.codice} {a.nome}: pixel diversi {trovati}")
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
        f"Esito: **{finale}**, solo come riferimento osservativo e solo per le coppie "
        "utilizzabili qui sotto. Non è una misura di accuratezza e non cambia nessun punteggio.",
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
        f"Una coppia è utilizzabile se l'etichetta EMS è indipendente, il passaggio è entro "
        f"{gfm.MAX_SCARTO / timedelta(hours=1):.0f} ore, il satellite riprende almeno il "
        f"{_percento(gfm.MIN_RIPRESA)} dell'area e GFM può giudicarne almeno il "
        f"{_percento(gfm.MIN_OSSERVABILE)}. I criteri sono stati fissati dopo aver visto tempi, "
        "impronte e la sola area di Forlì, prima di misurare le altre.",
        "",
        "«Osservabile» vuol dire ripreso e non escluso da GFM. Il resto **non è asciutto**: "
        "non si sa.",
        "",
        "## Ogni prodotto EMS",
        "",
        "| Evento | Area | Prodotto EMS | Immagine EMS (UTC) | Passaggio GFM (UTC) | Orbita "
        "| Scarto | Ripresa | Osservabile | Referenza | Usabile |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for x in righe:
        p, q = x.prodotto, x.passaggio
        ems = f"{p.sensore} {p.acquisito:%Y-%m-%d %H:%M}" if p.acquisito else "—"
        r.append(
            f"| {x.evento} | {x.area.numero} {x.area.nome} | {p.tipo} {p.numero} | {ems} "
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
        "| Evento | Area | km² | Orbita assoluta | Ripresi | Osservabili | Acqua GFM (km²) |",
        "|---|---|---|---|---|---|---|",
    ]
    for e in s.eventi:
        for a in e.aree:
            for m in a.misure:
                piena = f"{m.piena * 400 / 1e6:.1f}".replace(".", ",")
                r.append(
                    f"| {e.codice} | {a.numero} {a.nome} | {gfm.area_km2(a):.0f} | {m.orbita} "
                    f"| {_percento(m.visti / m.pixel)} | {_percento(m.osservabili / m.pixel)} "
                    f"| {piena} |"
                )
    r += [
        "",
        f"In questa corsa {rifatte} misure sono state rifatte dai raster e tornano identiche."
        if rifatte is not None
        else "In questa corsa i raster non c'erano: i pixel sono quelli scritti nello snapshot.",
        "",
        "## Ritardi",
        "",
        "| Evento | Passaggio GFM (UTC) | Pubblicato dopo | Versione |",
        "|---|---|---|---|",
    ]
    visti: set[tuple[str, int]] = set()
    versioni = {i.id: i.versione for e in s.eventi for sc in e.scene for i in sc.item}
    for x in righe:
        q = x.passaggio
        if q is None or (x.evento, q.orbita) in visti:
            continue
        visti.add((x.evento, q.orbita))
        attesa = _ore(q.ritardo) if q.ritardo else f"riprocessato il {q.pubblicato:%Y-%m-%d}"
        versione = ", ".join(sorted({versioni[i] for i in q.item}))
        r.append(f"| {x.evento} | {q.inizio:%Y-%m-%d %H:%M} | {attesa} | {versione} |")
    r += [
        "",
        "## Limiti",
        "",
        "- L'impronta della singola immagine EMS dentro l'area non è pubblicata qui: si assume "
        "che copra l'area.",
        "- Il passaggio utile in Romagna è del 22 maggio 2023: vede la piena che resta, "
        "non il picco.",
        "- Il prodotto GFM del 2023 è un riprocessamento: non dice in quanto tempo "
        "sarebbe arrivato allora.",
        "- A Sesto Fiorentino GFM copre l'area ma nel passaggio indipendente vede quasi niente "
        "acqua: come confronto vale poco. Il caso solido è la Romagna.",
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
