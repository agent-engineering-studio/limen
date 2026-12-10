"""Il dossier del workspace territoriale in PDF (#848): un insieme di comuni.

Le stesse pagine del rapporto delle regioni (``regioni_pdf``: carattere,
stili, intestazione, piè di pagina e attribuzione Copernicus), con una
scheda per comune: la classe di adesso per pericolo con l'etichetta e
l'intervallo di punteggio, le scadenze dell'ultima corsa previsionale, la
copertura dei dati e il confine. Nessun testo dell'AI: solo numeri.

«Non misurato» resta scritto per esteso: un pericolo senza segnale non è
mai «nessuno».
"""

from __future__ import annotations

import io
import math
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from reportlab.graphics.shapes import Drawing, Polygon
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, Spacer, Table, TableStyle

from limen.report.regioni_pdf import (
    _CLASSE,
    _COLORE,
    _TESTO_SCURO,
    NOME_PERICOLO,
    _stili,
    _t,
    documento,
    intestazione,
    piede_pagina,
)

_ROMA = ZoneInfo("Europe/Rome")
_TITOLO = "Dossier del workspace"
_LATO_CONFINE = 34 * mm
_STATO_CORSA = {
    "failed": "corsa fallita: scadenze non note",
    "missing": "nessuna traccia della corsa: scadenze non note",
}


def _ora(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(_ROMA).strftime("%d/%m %H:%M")


def _num(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def _intervallo(r: tuple[float, float]) -> str:
    return f"{_num(r[0])}-{_num(r[1])}"


def _classe(level: str, intervalli: dict[str, tuple[float, float]]) -> str:
    """L'etichetta con l'intervallo di punteggio: il colore non basta da solo."""
    r = intervalli.get(level)
    etichetta = _CLASSE.get(level, level)
    return f"{etichetta} ({_intervallo(r)})" if r else etichetta


def _cella_classe(level: str | None, testo: str, stili: dict[str, Any]) -> tuple[Any, str]:
    if level is None:
        return Paragraph(f"<i>{_t(testo)}</i>", stili["dato"]), "#ffffff"
    colore_testo = "#111827" if level in _TESTO_SCURO else "#ffffff"
    return (
        Paragraph(f'<font color="{colore_testo}"><b>{_t(testo)}</b></font>', stili["dato"]),
        _COLORE.get(level, "#ffffff"),
    )


def _adesso(
    entry: dict[str, Any], hazard: str, intervalli: dict[str, Any]
) -> tuple[str | None, str]:
    h = entry["hazards"].get(hazard)
    if h is None or not h.get("measured", True):
        return None, "non misurato: il segnale non è arrivato, non vuol dire nessun pericolo"
    return str(h["class"]), f"{_classe(str(h['class']), intervalli)} · {_num(float(h['score']))}"


def _scadenze(corsa: dict[str, Any] | None, intervalli: dict[str, Any]) -> str:
    if corsa is None:
        return "previsione non letta"
    if corsa["state"] in _STATO_CORSA:
        return _STATO_CORSA[corsa["state"]]
    parti: list[str] = []
    for s in corsa["steps"]:
        if not s["stored"]:
            stato = "sotto Moderato o non archiviata"
        elif not s["measured"] or s["level"] is None:
            stato = "non misurato"
        else:
            stato = _classe(str(s["level"]), intervalli)
        parti.append(f"+{s['horizon_h']} h ({_ora(s['valid_at'])}): {stato}")
    testo = " · ".join(parti) if parti else "nessuna scadenza"
    return f"corsa delle {_ora(corsa['slot'])} — {testo}"


def _anelli(geometry: dict[str, Any]) -> list[list[list[float]]]:
    if geometry["type"] == "Polygon":
        return list(geometry["coordinates"])
    if geometry["type"] == "MultiPolygon":
        return [anello for poligono in geometry["coordinates"] for anello in poligono]
    return []


def confine(geometry: dict[str, Any], lato: float = _LATO_CONFINE) -> Drawing | None:
    """Il confine del comune disegnato in un quadrato di ``lato`` punti;
    longitudine compressa con il coseno della latitudine, come su una carta."""
    anelli = [a for a in _anelli(geometry) if len(a) >= 3]
    if not anelli:
        return None
    lons = [p[0] for a in anelli for p in a]
    lats = [p[1] for a in anelli for p in a]
    k = math.cos(math.radians((min(lats) + max(lats)) / 2))
    larghezza = (max(lons) - min(lons)) * k
    altezza = max(lats) - min(lats)
    scala = (lato - 4) / max(larghezza, altezza, 1e-9)
    dx = (lato - larghezza * scala) / 2
    dy = (lato - altezza * scala) / 2
    d = Drawing(lato, lato)
    for a in anelli:
        punti: list[float] = []
        for lon, lat, *_ in a:
            punti += [dx + (lon - min(lons)) * k * scala, dy + (lat - min(lats)) * scala]
        d.add(
            Polygon(
                punti,
                fillColor=colors.HexColor("#eef1f5"),
                strokeColor=colors.HexColor("#374151"),
                strokeWidth=0.6,
            )
        )
    return d


def _copertura(coverage: dict[str, Any] | None) -> str:
    if coverage is None or coverage.get("cells") is None:
        return "Copertura dei dati non letta."
    parti = []
    for layer in coverage["layers"]:
        quota = layer["coverage"]
        valore = "non so" if quota is None else f"{round(quota * 100)} %"
        parti.append(f"{layer['name']}: {valore}")
    return f"Celle del comune: {coverage['cells']}. " + "; ".join(parti)


def _scheda(
    entry: dict[str, Any],
    pericoli: list[str],
    intervalli: dict[str, dict[str, tuple[float, float]]],
    stili: dict[str, Any],
) -> list[Any]:
    titolo = Paragraph(
        f"{_t(entry['name'])} <font size=9 color='#6b7280'>ISTAT {_t(entry['istat_code'])}</font>",
        stili["regione"],
    )
    if not entry["found"]:
        return [titolo, Paragraph("Comune non trovato.", stili["sotto"]), Spacer(1, 8)]
    righe_dato = [
        Paragraph(_t(f"Regione: {entry['region']}"), stili["dato"]),
    ]
    if entry.get("computed_at"):
        righe_dato.append(
            Paragraph(_t(f"Celle calcolate il {_ora(entry['computed_at'])}"), stili["dato"])
        )
    disegno = confine(entry["boundary"]) if entry.get("boundary") else None
    testa = (
        Table([[righe_dato, disegno]], colWidths=[None, _LATO_CONFINE + 4], hAlign="LEFT")
        if disegno is not None
        else Table([[righe_dato]], hAlign="LEFT")
    )
    testa.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    tabella: list[list[Any]] = [
        [
            Paragraph("<b>Pericolo</b>", stili["dato"]),
            Paragraph("<b>Adesso</b>", stili["dato"]),
            Paragraph("<b>Prossime 72 ore</b>", stili["dato"]),
        ]
    ]
    stile: list[Any] = [
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d1d5db")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    for i, h in enumerate(pericoli, start=1):
        level, testo = _adesso(entry, h, intervalli[h])
        cella, fondo = _cella_classe(level, testo, stili)
        tabella.append(
            [
                Paragraph(_t(NOME_PERICOLO[h]), stili["dato"]),
                cella,
                Paragraph(_t(_scadenze(entry["forecast"].get(h), intervalli[h])), stili["dato"]),
            ]
        )
        stile.append(("BACKGROUND", (1, i), (1, i), colors.HexColor(fondo)))
    t = Table(tabella, colWidths=[26 * mm, 52 * mm, None], hAlign="LEFT")
    t.setStyle(TableStyle(stile))
    return [
        KeepTogether([titolo, testa, Spacer(1, 4), t]),
        Spacer(1, 4),
        Paragraph(_t(_copertura(entry.get("coverage"))), stili["sotto"]),
        Spacer(1, 12),
    ]


def dossier_pdf(
    entries: list[dict[str, Any]],
    *,
    pericoli: list[str],
    intervalli: dict[str, dict[str, tuple[float, float]]],
    generato: datetime,
    versione: str,
) -> bytes:
    """Il PDF dei comuni passati, nell'ordine dato.

    ``intervalli`` è, per pericolo, l'intervallo di punteggio di ogni classe
    (dallo YAML del pericolo). L'attribuzione Copernicus è nel piè di pagina
    quando il dossier mostra l'alluvione.
    """
    stili = _stili()
    buffer = io.BytesIO()
    quando = generato.astimezone(_ROMA).strftime("%d/%m/%Y alle %H:%M")
    pagina = piede_pagina(
        f"{_TITOLO} · versione {versione}",
        generato,
        destra=None,
        copernicus="flood" in pericoli,
    )
    doc = documento(buffer, _TITOLO)
    storia: list[Any] = [
        intestazione(_TITOLO, f"Generato il {quando} · Limen {versione}", stili),
        Spacer(1, 6),
        Paragraph(
            _t(
                "Per ogni comune la classe di adesso della cella peggiore, per pericolo, con "
                "l'intervallo di punteggio della classe, e le scadenze dell'ultima corsa "
                "previsionale. «Non misurato» vuol dire che il segnale dinamico non è "
                "arrivato: non è un pericolo nullo. I colori sono il pericolo stimato da "
                "Limen, non un livello di allerta: l'allerta che vale è quella del "
                "bollettino della Protezione Civile."
            ),
            stili["sotto"],
        ),
        Spacer(1, 10),
    ]
    for entry in entries:
        storia.extend(_scheda(entry, pericoli, intervalli, stili))
    doc.build(storia, onFirstPage=pagina, onLaterPages=pagina)
    return buffer.getvalue()


__all__ = ["confine", "dossier_pdf"]
