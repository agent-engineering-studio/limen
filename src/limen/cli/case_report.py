"""``limen case-report`` — il caso di piena congelato, rifatto senza rete (#1075).

Legge lo snapshot dell'Isarco (4-5 agosto 2021) dal pacchetto, ne verifica le
impronte e scrive in ``LIMEN_REPORTS_DIR`` il rapporto Markdown con la
provenienza, le metriche e la figura. Niente database, niente rete, niente
modelli. Il rapporto è solo osservativo: non è un replay di una previsione e non
tocca punteggi, soglie o allerte.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

from limen.cli import provenienza
from limen.core.caso_osservato import (
    CASI,
    UNITA,
    Chiave,
    Finestra,
    Manifest,
    Osservazione,
    SerieLetta,
    disponibilita,
    leggi_caso,
    massimo,
    somma_oraria,
)
from limen.core.logging import get_logger

log = get_logger(__name__)

CASO = "isarco-2021-08"
REPORTS_DIR = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))
_ROMA = ZoneInfo("Europe/Rome")
#: Okabe-Ito: distinguibili anche con una visione dei colori alterata; ogni
#: linea ha comunque il suo nome scritto accanto.
_COLORI = ("#0072b2", "#b34700", "#00795a")


def _it(x: float, cifre: int = 1) -> str:
    return f"{x:.{cifre}f}".replace(".", ",")


def _ora(t: datetime) -> str:
    return t.astimezone(_ROMA).strftime("%d/%m %H:%M")


def esiti(m: Manifest, serie: Mapping[Chiave, SerieLetta]) -> dict[str, tuple[str, str]]:
    """L'esito dell'archivio e quello del replay, ognuno con il suo motivo."""
    buchi = sum(s.copertura.attese - s.copertura.presenti for s in serie.values())
    diverse = sum(s.confronto.diverse for s in serie.values() if s.confronto)
    contrari = sum(s.doppioni.divergenti for s in serie.values())
    if buchi or diverse or contrari:
        archivio = (
            "INCONCLUSIVE",
            f"{buchi} letture mancanti, {diverse} diverse fra i due canali, "
            f"{contrari} ripetute con un altro valore: vanno spiegate prima",
        )
    else:
        archivio = ("GO", "ogni serie è completa e i due canali concordano su ogni istante comune")
    replay = (
        (
            "INCONCLUSIVE",
            "nessuna previsione emessa allora: una rianalisi non la sostituisce",
        )
        if not m.previsioni_emesse
        else ("INCONCLUSIVE", "previsioni presenti ma non ancora confrontate")
    )
    return {"archivio": archivio, "replay": replay}


def _buchi(s: SerieLetta) -> str:
    return "; ".join(f"{_ora(t)} ({n})" for t, n in s.copertura.buchi) or "nessuno"


def testo(m: Manifest, serie: Mapping[Chiave, SerieLetta]) -> str:
    esito = esiti(m, serie)
    r = [
        f"# {m.titolo}",
        "",
        f"Snapshot `{m.caso}` versione {m.versione}, licenza {m.licenza}. "
        f"Dal {_ora(m.finestra.inizio)} al {_ora(m.finestra.fine)}, ora italiana.",
        "",
        "| Domanda | Esito | Perché |",
        "|---|---|---|",
        f"| Le osservazioni bastano a ricostruire la piena? | **{esito['archivio'][0]}** "
        f"| {esito['archivio'][1]} |",
        f"| Si può rifare una previsione di allora? | **{esito['replay'][0]}** "
        f"| {esito['replay'][1]} |",
        "",
        "Un solo episodio non autorizza a cambiare un punteggio, una soglia o un'allerta.",
        "",
        "## Copertura e massimi",
        "",
        "| Stazione | Variabile | Letture | Buchi | Massimo | Quando |",
        "|---|---|---|---|---|---|",
    ]
    for (codice, variabile), s in serie.items():
        nome = f"{m.stazioni[codice].nome} (`{codice}`)"
        letture = f"{s.copertura.presenti}/{s.copertura.attese}"
        if variabile == "pioggia":
            totale = sum(o.valore for o in s.osservazioni if o.valore is not None)
            picco, quando = f"{_it(totale)} mm in tutto", "—"
        elif (p := massimo(s.osservazioni)) is not None and p.valore is not None:
            picco, quando = f"{_it(p.valore)} {UNITA[variabile]}", _ora(p.istante)
            pari = sum(1 for o in s.osservazioni if o.valore == p.valore) - 1
            if pari:
                quando += (
                    f" (stesso valore in altre {pari})"
                    if pari > 1
                    else " (stesso valore in un'altra)"
                )
        else:
            picco, quando = "non misurato", "—"
        r.append(f"| {nome} | {variabile} | {letture} | {_buchi(s)} | {picco} | {quando} |")
    r += [
        "",
        "## Provincia e Open Data Hub",
        "",
        f"{m.origine}.",
        "",
        "| Stazione | Variabile | Istanti comuni | Valori diversi | Doppioni | In contraddizione |",
        "|---|---|---|---|---|---|",
    ]
    for (codice, variabile), s in serie.items():
        c = s.confronto
        r.append(
            f"| `{codice}` | {variabile} | "
            + (f"{c.comuni} | {c.diverse}" if c else "un canale solo | —")
            + f" | {s.doppioni.uguali} | {s.doppioni.divergenti} |"
        )
    r += [
        "",
        "## Che cosa era già sull'Open Data Hub",
        "",
        f"Letture misurate fino alle {_ora(m.cutoff_esempio)}, prendendo alla lettera l'ora di "
        "registrazione scritta dall'Hub. Le utilizzabili sono un minimo: se quell'ora fosse "
        "locale e non UTC, sarebbero di più. «Tardive» riguarda solo l'Hub: quando le abbia "
        "pubblicate la Provincia non si sa. «Ignote»: nessun canale dà un'ora di registrazione.",
        "",
        "| Stazione | Variabile | Utilizzabili | Tardive | Ignote | Mancanti |",
        "|---|---|---|---|---|---|",
    ]
    for (codice, variabile), s in serie.items():
        d = disponibilita(s.osservazioni, m.cutoff_esempio)
        r.append(f"| `{codice}` | {variabile} | " + " | ".join(str(n) for n in d.values()) + " |")
    r += ["", "## Limiti", ""]
    r += [f"- {x}." for x in (*m.limiti, f"qualità {m.maschera_qualita}", m.impatto_indipendente)]
    r += ["", "## Licenza", "", *(f"- {x}" for x in m.fonti_licenza)]
    r += ["", "## Trasformazioni", "", *(f"- {x}." for x in m.trasformazioni)]
    r += ["", "## File originali", "", "| File | Scaricato (UTC) | SHA-256 |", "|---|---|---|"]
    r += [f"| `{g.file}` | {g.scaricato:%Y-%m-%d %H:%M} | `{g.sha256[:16]}…` |" for g in m.grezzi]
    r += ["", f"Attribuzione: {m.attribuzione}.", ""]
    return "\n".join(r)


def metriche(m: Manifest, serie: Mapping[Chiave, SerieLetta]) -> dict[str, object]:
    esito = esiti(m, serie)
    return {
        "schema": "case-report/1",
        "case": m.caso,
        "snapshot_version": m.versione,
        "series": len(serie),
        "readings_expected": sum(s.copertura.attese for s in serie.values()),
        "readings_present": sum(s.copertura.presenti for s in serie.values()),
        "channel_mismatches": sum(s.confronto.diverse for s in serie.values() if s.confronto),
        "duplicates": sum(s.doppioni.uguali for s in serie.values()),
        "conflicting_duplicates": sum(s.doppioni.divergenti for s in serie.values()),
        "archive_outcome": esito["archivio"][0],
        "replay_outcome": esito["replay"][0],
    }


# --- figura ---------------------------------------------------------------

_X0, _X1 = 80.0, 750.0


def _scala_x(t: datetime, f: Finestra) -> float:
    return _X0 + (_X1 - _X0) * ((t - f.inizio) / (f.fine - f.inizio))


def _testo(
    x: float, y: float, s: str, *, colore: str = "#405969", px: int = 15, dove: str = "start"
) -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" fill="{colore}" font-size="{px}" '
        f'text-anchor="{dove}">{escape(s)}</text>'
    )


def _linee(osservazioni: Sequence[Osservazione], f: Finestra, y0: float, scala: float) -> list[str]:
    """Un tratto per ogni sequenza senza buchi: dove manca una lettura la linea si ferma."""
    tratti: list[list[str]] = [[]]
    for o in osservazioni:
        if o.valore is None:
            tratti.append([])
        else:
            tratti[-1].append(f"{_scala_x(o.istante, f):.1f} {y0 - o.valore * scala:.1f}")
    return ["M" + " L".join(t) for t in tratti if t]


def _mancante(da: float, a: float, alto: float, basso: float) -> str:
    return (
        f'<rect class="mancante" x="{da:.1f}" y="{alto:.0f}" width="{max(a - da, 1):.1f}" '
        f'height="{basso - alto:.0f}" fill="#c9d3d9"/>'
    )


def figura(m: Manifest, serie: Mapping[Chiave, SerieLetta]) -> str:
    """Pioggia oraria sopra, portate sotto, sullo stesso asse dei tempi."""
    f = m.finestra
    corpo = [
        _testo(30, 38, m.titolo, colore="#142b39", px=24),
        _testo(
            30,
            62,
            "Misure della Provincia di Bolzano, grezze e non validate. Ora italiana.",
        ),
        _testo(30, 96, f"Pioggia a {m.stazioni['37100MS'].nome} (mm in un'ora)", colore="#142b39"),
    ]
    alto, basso = 110.0, 220.0
    ore = somma_oraria(serie["37100MS", "pioggia"].osservazioni, f)
    tetto = max([10.0, *(v for _, v in ore if v is not None)])
    for t, v in ore:
        x, larga = _scala_x(t, f), (_X1 - _X0) / len(ore)
        if v is None:
            corpo.append(_mancante(x, x + larga, alto, basso))
        elif v > 0:
            h = (basso - alto) * v / tetto
            corpo.append(
                f'<rect x="{x + 1:.1f}" y="{basso - h:.1f}" width="{larga - 2:.1f}" '
                f'height="{h:.1f}" fill="#4f7f9b"/>'
            )
    corpo += [
        _testo(72, basso + 5, "0", dove="end"),
        _testo(72, alto + 5, _it(tetto, 0), dove="end"),
    ]

    alto2, basso2 = 350.0, 560.0
    portate = [(k, s) for k, s in serie.items() if k[1] == "portata"]
    picchi = [p for _, s in portate if (p := massimo(s.osservazioni)) is not None]
    cima = max([p.valore or 0.0 for p in picchi] + [1.0]) * 1.1
    scala = (basso2 - alto2) / cima
    corpo.append(_testo(30, 268, "Portata dei fiumi (m³/s)", colore="#142b39"))
    for i, ((codice, _), s) in enumerate(portate):
        colore = _COLORI[i % len(_COLORI)]
        passo = timedelta(minutes=s.serie.passo_minuti)
        for t, n in s.copertura.buchi:
            corpo.append(_mancante(_scala_x(t, f), _scala_x(t + passo * n, f), alto2, basso2))
        corpo += [
            f'<path d="{d}" fill="none" stroke="{colore}" stroke-width="2.5"/>'
            for d in _linee(s.osservazioni, f, basso2, scala)
        ]
        p = massimo(s.osservazioni)
        picco = f": massimo {_it(p.valore)} m³/s, {_ora(p.istante)}" if p and p.valore else ""
        corpo.append(_testo(30, 290 + 21 * i, m.stazioni[codice].nome + picco, colore=colore))
    for v in (0, 50, 100, 150, 200):
        if v <= cima:
            corpo.append(_testo(72, basso2 - v * scala + 5, str(v), dove="end"))
    for base in (basso, basso2):
        corpo.append(f'<line x1="{_X0}" y1="{base}" x2="{_X1}" y2="{base}" stroke="#94a9b5"/>')
    for k in range(0, 49, 12):
        t = f.inizio + timedelta(hours=k)
        x = _scala_x(t, f)
        for su, giu in ((alto, basso), (alto2, basso2)):
            corpo.append(f'<line x1="{x:.1f}" y1="{su}" x2="{x:.1f}" y2="{giu}" stroke="#dde5ea"/>')
        corpo.append(_testo(x, basso2 + 22, _ora(t), px=13, dove="middle"))
    fonte = f"Fonte: Provincia autonoma di Bolzano, {m.licenza}. Il grigio è dato mancante."
    corpo.append(_testo(30, 612, fonte, px=13))
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 810 630" role="img" '
        f'aria-labelledby="tit des"><title id="tit">{escape(m.titolo)}</title>'
        '<desc id="des">Pioggia oraria a Vipiteno e portata misurata in tre stazioni, '
        "sullo stesso asse dei tempi.</desc>"
        '<rect width="810" height="630" rx="16" fill="#f8fafc"/>'
        '<g font-family="system-ui, sans-serif">' + "".join(corpo) + "</g></svg>\n"
    )


async def run(cartella: Path | None = None) -> int:
    m, serie = leggi_caso(cartella or CASI / CASO)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report = provenienza.scrivi_report(REPORTS_DIR / f"caso_{m.caso}.md", testo(m, serie))
    numeri = metriche(m, serie)
    report.with_suffix(".metriche.json").write_text(
        json.dumps(numeri, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report.with_suffix(".svg").write_text(figura(m, serie), encoding="utf-8")
    log.info("case_report.done", report=str(report), **numeri)
    return 0
