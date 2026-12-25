"""``limen forecast-vs-bulletin`` — gli eventi veri contro Limen e il bollettino DPC (#1054).

Per ogni evento di ``verifiche_eventi`` rifà il confronto di ``bulletin-check``
con la previsione a +24 ore salvata in ``comune_alerts`` e il bollettino emesso il
giorno prima, dall'archivio ufficiale. Per ogni giorno conta anche le zone di
allerta in avviso, con e senza un evento: i falsi allarmi e il tasso di base.

Solo previsioni salvate prima dell'evento: niente si ricalcola, niente si scrive
nel database. Se l'elenco dei bollettini non si legge il comando si ferma: un
guasto di rete non deve sembrare un bollettino mai uscito.
"""

from __future__ import annotations

import csv
import os
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from dpc_radar.bulletins import Bulletin, name_on

from limen.cli import provenienza
from limen.core import benchmark as bm
from limen.core.catalogo_verita import configurazione
from limen.core.confronto_bollettino import confronta, giorno_italiano
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.rapporto_bollettino import (
    CASI,
    Avvisi,
    EventoConfrontato,
    Riepilogo,
    ZonaGiorno,
    assegna_episodi,
    riepiloga,
    zone_giorno,
)
from limen.data.db import lifespan_pool
from limen.data.repos import comune_alerts_repo
from limen.data.repos.verifiche_eventi_repo import RigaVerifica, elenca_corrette
from limen.integrations._http import SharedHttpClient
from limen.integrations.dpc import bollettini

log = get_logger(__name__)

REPORTS_DIR = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))
_NOMI = {
    HazardType.LANDSLIDE: "Frane",
    HazardType.FLOOD: "Allagamenti",
    HazardType.WILDFIRE: "Incendi",
}
_COLONNE = (
    "pericolo", "tipo", "giorno", "luogo", "slug", "caso", "limen", "bollettino",
    "livello_bollettino", "previsione_scritta", "bollettino_emesso", "versione_parametri",
)  # fmt: skip


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def _intervallo(i: bm.Intervallo | None) -> str:
    if i is None or i.stima is None:
        return "—"
    return f"{_pct(i.stima)} (da {_pct(i.basso)} a {_pct(i.alto)})"


def _punti(i: bm.Intervallo | None) -> str:
    if i is None or i.stima is None or i.basso is None or i.alto is None:
        return "—"
    return f"{i.stima * 100:+.1f} punti (da {i.basso * 100:+.1f} a {i.alto * 100:+.1f})"


def _ore(x: float | None, n: int) -> str:
    return "—" if x is None else f"{x:.0f} h (su {n})"


def _falsi(a: Avvisi | None) -> str:
    if a is None:
        return "—"
    return f"{a.senza_evento} su {a.zone} ({_pct(a.falsi)})"


def _sezione(r: Riepilogo, p: bm.Protocollo) -> list[str]:
    incendi = r.hazard is HazardType.WILDFIRE
    stato = (
        "campione sufficiente"
        if r.sufficiente
        else f"INCONCLUSIVE: servono {p.min_events} eventi confrontabili "
        f"da {p.min_episodes} episodi"
    )
    casi = ("visto da Limen", "mancato da Limen") if incendi else CASI
    righe = [
        f"## {_NOMI[r.hazard]}",
        "",
        f"**{stato}.** Eventi {r.eventi}, confrontabili {r.confrontabili}, episodi {r.episodi}.",
        "",
        "| Caso | Eventi |",
        "|---|---|",
        *(f"| {c} | {r.casi.get(c, 0)} |" for c in casi),
        f"| non confrontabile | {r.eventi - r.confrontabili} |",
        "",
    ]
    if r.motivi:
        righe += ["Che cosa mancava:", "", *(f"- {m}: {n}" for m, n in r.motivi.items()), ""]
    dpc = r.avvisi_bollettino
    righe += [
        "| | Limen | Bollettino |",
        "|---|---|---|",
        f"| Eventi colti (intervallo {p.livello:.0%}) | {_intervallo(r.limen)} "
        f"| {_intervallo(r.bollettino)} |",
        f"| Tasso di base: comuni-giorno in avviso | {_pct(r.avvisi_limen.quota_comuni)} "
        f"| {_pct(dpc.quota_comuni if dpc else None)} |",
        f"| Anticipo mediano dei colti | {_ore(r.ore_limen, r.con_ora_limen)} "
        f"| {_ore(r.ore_bollettino, r.con_ora_bollettino)} |",
        f"| Zone-giorno in avviso senza un evento noto | {_falsi(r.avvisi_limen)} "
        f"| {_falsi(dpc)} |",
        "",
    ]
    if not incendi:
        righe += [f"Differenza fra i colti, Limen meno bollettino: {_punti(r.differenza)}.", ""]
    righe += [
        f"Zone-giorno: {r.zone_giorno}, confrontabili {r.zone_confrontabili}, "
        f"con un evento {r.zone_con_evento}.",
        "",
    ]
    return righe


def testo(
    riepiloghi: Sequence[Riepilogo],
    dal: date,
    al: date,
    senza_bollettino: Sequence[date],
    non_letti: Sequence[date],
    p: bm.Protocollo,
) -> str:
    inconclusivo = any(not r.sufficiente for r in riepiloghi if r.hazard is not HazardType.WILDFIRE)
    ore = configurazione().episodio_ore
    righe = [
        f"# {'INCONCLUSIVE — ' if inconclusivo else ''}Limen e il bollettino DPC, "
        "contro gli eventi veri",
        "",
        f"Giorni: **{dal} → {al}**. Solo previsioni uscite prima della mezzanotte che apre il "
        "giorno dell'evento. Questa è una misura: nessuna soglia cambia.",
        "",
        "Bollettino: CC BY 4.0, Dipartimento della Protezione Civile. "
        f"Giorni senza bollettino del giorno prima: {len(senza_bollettino)}; "
        f"non letti per un guasto: {len(non_letti)}.",
        "",
    ]
    for r in riepiloghi:
        righe += _sezione(r, p)
    righe += [
        "## Come si legge",
        "",
        "- **Limen avvisa**: riga a +24 ore in allerta per almeno un comune dell'evento.",
        "- **Il bollettino avvisa**: almeno giallo per il giorno dopo. Rischio idrogeologico per "
        "le frane, il più alto fra idraulico e idrogeologico per gli allagamenti.",
        "- **Zona-giorno**: una zona di allerta in un giorno. Per Limen è in avviso se lo è "
        "almeno un suo comune. Conta solo se tutti i suoi comuni hanno una previsione valida.",
        f"- **Episodio**: eventi della stessa regione a non più di {ore:.0f} ore l'uno "
        f"dall'altro. Gli intervalli ricampionano gli episodi ({p.repliche} repliche, "
        f"seme {p.seme}).",
        "- **Anticipo**: solo per gli eventi con l'ora nota.",
        "",
        "## Limiti",
        "",
        "- Gli eventi vengono dalla stampa: mancano quelli piccoli o in zone poco abitate. "
        "I falsi allarmi sono sovrastimati per entrambi.",
        "- L'ultima previsione di Limen può essere di qualche ora più recente del bollettino. "
        "Le corse prima si sovrascrivono: l'anticipo di Limen è un minimo.",
        "- La riga a +24 ore guarda un'ora sola, il bollettino tutto il giorno: per un evento "
        "di notte Limen parte svantaggiato.",
        "- Una corsa finita dopo mezzanotte sostituisce la previsione valida: quei casi sono "
        "«scritta a giorno iniziato».",
        "- Il rischio temporali non conta come avviso del bollettino: può gonfiare «solo Limen».",
        "- La regola di allerta può cambiare durante la raccolta: ogni evento nel CSV porta "
        "la versione dei parametri (vuota = quella di base).",
    ]
    return "\n".join(righe)


def _si_no(x: bool | None) -> str:
    return "" if x is None else "si" if x else "no"


def disaccordi(
    eventi: Sequence[EventoConfrontato], zone: Sequence[ZonaGiorno]
) -> list[dict[str, str]]:
    """Le righe per la #1055: gli eventi che almeno uno dei due non ha visto, e le
    zone-giorno senza evento in cui uno solo avvisa."""
    out: list[dict[str, str]] = []
    for e in eventi:
        if not e.confrontabile or e.caso in ("entrambi", "visto da Limen"):
            continue
        comuni, dpc = e.esito["limen"]["comuni"], e.esito["bollettino"]
        livelli = [z["livello"] for z in dpc.get("zone", []) if z["livello"] is not None]
        versioni = {r["versione_parametri"] for r in comuni} - {None}
        out.append(
            {
                "pericolo": e.hazard.value,
                "tipo": "evento",
                "giorno": giorno_italiano(e.quando).isoformat(),
                "luogo": e.luogo,
                "slug": e.slug,
                "caso": e.caso,
                "limen": _si_no(e.limen),
                "bollettino": _si_no(e.bollettino),
                "livello_bollettino": str(max(livelli)) if livelli else "",
                "previsione_scritta": max(
                    (r["calcolata"] for r in comuni if r["calcolata"]), default=""
                ),
                "bollettino_emesso": dpc.get("emesso", ""),
                "versione_parametri": "|".join(str(v) for v in sorted(versioni)),
            }
        )
    for z in zone:
        if z.evento or z.bollettino is None or z.limen is None or z.limen is z.bollettino:
            continue
        out.append(
            {
                "pericolo": z.hazard.value,
                "tipo": "zona-giorno senza evento",
                "giorno": z.giorno.isoformat(),
                "luogo": f"{z.zona} ({z.regione})" if z.regione else z.zona,
                "caso": "solo Limen" if z.limen else "solo bollettino",
                "limen": _si_no(z.limen),
                "bollettino": _si_no(z.bollettino),
                "livello_bollettino": str(z.livello),
            }
        )
    return out


def scrivi(corpo: str, righe: Sequence[dict[str, str]], dal: date, al: date) -> tuple[Path, Path]:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    md = REPORTS_DIR / f"limen_e_bollettino_{dal}_{al}.md"
    tabella = md.with_name(md.stem + "_disaccordi.csv")
    with tabella.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, _COLONNE, restval="", lineterminator="\n")
        w.writeheader()
        w.writerows(righe)
    return provenienza.scrivi_report(md, corpo), tabella


async def _leggi_giorno(
    giorno: date, eventi: Sequence[RigaVerifica], bollettino: Bulletin | None
) -> tuple[list[tuple[RigaVerifica, str, dict[str, object]]], list[ZonaGiorno]]:
    """Gli eventi del giorno, con la regione del primo comune, e le sue zone."""
    fatti: list[tuple[RigaVerifica, str, dict[str, object]]] = []
    zone: list[ZonaGiorno] = []
    for hazard in HazardType:
        previsioni = await comune_alerts_repo.previsione_del_giorno_prima(hazard, giorno)
        per_istat = {p.istat: p for p in previsioni}
        miei = [e for e in eventi if e.hazard is hazard]
        for e in miei:
            noti = [per_istat[c] for c in e.comuni if c in per_istat]
            if not noti:
                log.warning("forecast_vs_bulletin.comuni_ignoti", slug=e.slug)
            regione = (noti[0].regione if noti else None) or ""
            fatti.append((e, regione, confronta(hazard, e.evento_at, noti, bollettino)))
        if bollettino is not None:
            colpiti = {c for e in miei for c in e.comuni}
            zone += zone_giorno(hazard, giorno, previsioni, bollettino, colpiti)
    return fatti, zone


async def run(dal: date | None, al: date | None) -> int:
    al = al or giorno_italiano(datetime.now(UTC)) - timedelta(days=1)
    p = bm.protocollo()
    fatti: list[tuple[RigaVerifica, str, dict[str, object]]] = []
    zone: list[ZonaGiorno] = []
    senza: list[date] = []
    non_letti: list[date] = []
    try:
        async with lifespan_pool():
            dal = dal or await comune_alerts_repo.primo_giorno_previsto()
            if dal is None or dal > al:
                log.error("forecast_vs_bulletin.nessun_giorno", dal=dal, al=al)
                return 1
            nomi = await bollettini.nomi()
            if not nomi:
                log.error("forecast_vs_bulletin.archivio_non_letto")
                return 1
            per_giorno: dict[date, list[RigaVerifica]] = {}
            for v in await elenca_corrette(
                dal=comune_alerts_repo.day_bounds(dal)[0], al=comune_alerts_repo.day_bounds(al)[1]
            ):
                per_giorno.setdefault(giorno_italiano(v.evento_at), []).append(v)
            for k in range((al - dal).days + 1):
                giorno = dal + timedelta(days=k)
                nome = name_on(nomi, giorno - timedelta(days=1))
                bollettino = await bollettini.scarica(nome) if nome else None
                if nome is None:
                    senza.append(giorno)
                elif bollettino is None:
                    non_letti.append(giorno)
                nuovi, sue = await _leggi_giorno(giorno, per_giorno.get(giorno, []), bollettino)
                fatti += nuovi
                zone += sue
    finally:
        await SharedHttpClient.aclose()

    episodi = assegna_episodi(
        [(v.slug, v.hazard, v.evento_at, v.comuni[0], regione) for v, regione, _ in fatti],
        configurazione(),
    )
    eventi = [
        EventoConfrontato(
            slug=v.slug,
            hazard=v.hazard,
            quando=v.evento_at,
            luogo=v.luogo,
            precisione_ora=v.precisione_ora,
            episodio=episodi[v.slug],
            esito=esito,
        )
        for v, _, esito in fatti
    ]
    riepiloghi = [riepiloga(h, eventi, zone, p) for h in HazardType]
    righe = disaccordi(eventi, zone)
    md, tabella = scrivi(testo(riepiloghi, dal, al, senza, non_letti, p), righe, dal, al)
    log.info(
        "forecast_vs_bulletin.done",
        report=str(md),
        disaccordi=str(tabella),
        eventi=len(eventi),
        zone_giorno=len(zone),
        inconclusive=[r.hazard.value for r in riepiloghi if not r.sufficiente],
    )
    return 0
