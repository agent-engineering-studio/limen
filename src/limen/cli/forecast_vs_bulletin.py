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
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from dpc_radar.bulletins import Bulletin, name_on

from limen.cli import provenienza
from limen.core import benchmark as bm
from limen.core.catalogo_verita import configurazione
from limen.core.confronto_bollettino import PrevisioneComune, confronta, giorno_italiano
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.rapporto_bollettino import (
    CASI,
    GIORNI_DI_RACCOLTA,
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
NOMI = {
    HazardType.LANDSLIDE: "Frane",
    HazardType.FLOOD: "Allagamenti",
    HazardType.WILDFIRE: "Incendi",
}
_COLONNE = (
    "pericolo", "tipo", "giorno", "luogo", "slug", "caso", "limen", "bollettino",
    "livello_bollettino", "livello_temporali", "previsione_scritta", "bollettino_emesso",
    "versione_parametri",
)  # fmt: skip


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def _intervallo(i: bm.Intervallo | None, sufficiente: bool) -> str:
    if i is None or i.stima is None:
        return "—"
    if not sufficiente:
        return f"{_pct(i.stima)}, campione insufficiente per un intervallo"
    if i.basso == i.alto:
        return f"{_pct(i.stima)}, episodi tutti concordi: intervallo non stimabile"
    return f"{_pct(i.stima)} (da {_pct(i.basso)} a {_pct(i.alto)})"


def _punti(i: bm.Intervallo | None, sufficiente: bool) -> str:
    if i is None or i.stima is None or i.basso is None or i.alto is None:
        return "—"
    if not sufficiente or i.basso == i.alto:
        return f"{i.stima * 100:+.1f} punti, senza un intervallo stimabile"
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
        f"## {NOMI[r.hazard]}",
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
        f"| Eventi colti (intervallo {p.livello:.0%}) | {_intervallo(r.limen, r.sufficiente)} "
        f"| {_intervallo(r.bollettino, r.sufficiente)} |",
        f"| Tasso di base: comuni-giorno in avviso | {_pct(r.avvisi_limen.quota_comuni)} "
        f"| {_pct(dpc.quota_comuni if dpc else None)} |",
        f"| Anticipo mediano, {'visti da Limen' if incendi else 'visti da entrambi'} "
        f"| {_ore(r.ore_limen, r.con_ora)} | {_ore(r.ore_bollettino, r.con_ora)} |",
        f"| Zone-giorno in avviso senza un evento noto | {_falsi(r.avvisi_limen)} "
        f"| {_falsi(dpc)} |",
        "",
    ]
    if not incendi:
        diff = _punti(r.differenza, r.sufficiente)
        righe += [f"Differenza fra i colti, Limen meno bollettino: {diff}.", ""]
    if r.solo_limen_con_temporali:
        righe += [
            f"Dei «solo Limen», {r.solo_limen_con_temporali} avevano nel bollettino "
            "almeno il giallo per temporali.",
            "",
        ]
    if r.comuni_per_evento is not None:
        righe += [f"Comuni per evento confrontabile, in media: {r.comuni_per_evento:.1f}.", ""]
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
        "- **Confrontabile**: ogni comune dell'evento ha una previsione valida e una zona nel "
        "bollettino. Un evento misurato a metà resta fuori anche se qualcuno avvisava.",
        "- **Anticipo**: solo per gli eventi con l'ora precisa (T1), e gli stessi per i due.",
        "",
        "## Limiti",
        "",
        "- Gli eventi vengono dalla stampa: mancano quelli piccoli o in zone poco abitate. "
        "I falsi allarmi sono sovrastimati per entrambi.",
        "- Il tasso di base è di un comune solo, l'evento può averne diversi: con più comuni il "
        "caso ne coglie di più, e il vantaggio è maggiore per Limen, che avvisa comune per comune.",
        f"- Un evento può entrare nel registro fino a {GIORNI_DI_RACCOLTA} giorni dopo: se il "
        "periodo arriva più vicino a oggi, gli ultimi falsi allarmi sono provvisori.",
        "- L'ultima previsione di Limen può essere di qualche ora più recente del bollettino. "
        "Le corse prima si sovrascrivono: l'anticipo di Limen è un minimo.",
        "- La riga a +24 ore guarda un'ora sola, il bollettino tutto il giorno: per un evento "
        "di notte Limen parte svantaggiato.",
        "- Una corsa finita dopo mezzanotte sostituisce la previsione valida: quei casi sono "
        "«scritta a giorno iniziato».",
        "- Il rischio temporali non conta come avviso del bollettino: può gonfiare «solo Limen».",
        "- Il motore può cambiare durante la raccolta e la sua versione non è salvata riga per "
        "riga: quelle in «Provenienza» sono del giorno del rapporto.",
        "- La regola di allerta può cambiare durante la raccolta: ogni evento nel CSV porta "
        "la versione dei parametri («base» = quella di partenza).",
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
        versioni = {
            "base" if r["versione_parametri"] is None else str(r["versione_parametri"])
            for r in comuni
        }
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
                "livello_temporali": "" if e.temporali is None else str(e.temporali),
                "previsione_scritta": max(
                    (r["calcolata"] for r in comuni if r["calcolata"]), default=""
                ),
                "bollettino_emesso": dpc.get("emesso", ""),
                "versione_parametri": "|".join(sorted(versioni)),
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
                "luogo": z.luogo,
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


def scrivi_metriche(md: Path, valori: dict[str, object]) -> None:
    md.with_suffix(".metriche.json").write_text(
        json.dumps(valori, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )


def metriche(r: Raccolta, riepiloghi: Sequence[Riepilogo]) -> dict[str, object]:
    """I numeri che il laboratorio conserva. L'esito dice se i casi bastano, non chi vince."""
    return {
        "outcome": "GO" if all(s.sufficiente for s in riepiloghi) else "inconclusive",
        "from": r.dal,
        "to": r.al,
        "days_without_bulletin": len(r.senza_bollettino),
        "days_unread": len(r.non_letti),
        "limen_errors": sum(e.confrontabile and not e.limen for e in r.eventi)
        + sum(bool(z.limen) and not z.evento for z in r.zone),
        "hazards": {
            s.hazard.value: {
                "events": s.eventi,
                "comparable": s.confrontabili,
                "episodes": s.episodi,
                "enough": s.sufficiente,
            }
            for s in riepiloghi
        },
    }


def _ignoto(istat: str) -> PrevisioneComune:
    return PrevisioneComune(
        istat=istat,
        nome=istat,
        lon=None,
        lat=None,
        valore=None,
        soglia=None,
        avviso=None,
        calcolata=None,
    )


type ComuneDelGiorno = tuple[tuple[HazardType, date], PrevisioneComune]


async def _leggi_giorno(
    giorno: date, eventi: Sequence[RigaVerifica], bollettino: Bulletin | None
) -> tuple[
    list[tuple[RigaVerifica, str, dict[str, object]]], list[ZonaGiorno], list[ComuneDelGiorno]
]:
    """Gli eventi del giorno, con la regione del primo comune, le sue zone e i comuni
    colpiti o in avviso."""
    fatti: list[tuple[RigaVerifica, str, dict[str, object]]] = []
    zone: list[ZonaGiorno] = []
    comuni: list[ComuneDelGiorno] = []
    for hazard in HazardType:
        previsioni = await comune_alerts_repo.previsione_del_giorno_prima(hazard, giorno)
        per_istat = {p.istat: p for p in previsioni}
        miei = [e for e in eventi if e.hazard is hazard]
        for e in miei:
            # Un codice sconosciuto resta nell'evento come «assente»: toglierlo lo
            # farebbe contare come calmo.
            suoi = [per_istat.get(c) or _ignoto(c) for c in e.comuni]
            if ignoti := [c for c in e.comuni if c not in per_istat]:
                log.warning("forecast_vs_bulletin.comuni_ignoti", slug=e.slug, comuni=ignoti)
            regione = next((p.regione for p in suoi if p.regione), "")
            fatti.append((e, regione, confronta(hazard, e.evento_at, suoi, bollettino)))
        colpiti = {c for e in miei for c in e.comuni}
        comuni += [((hazard, giorno), p) for p in previsioni if p.avviso or p.istat in colpiti]
        if bollettino is not None:
            zone += zone_giorno(hazard, giorno, previsioni, bollettino, colpiti)
    return fatti, zone, comuni


@dataclass(frozen=True, slots=True)
class Raccolta:
    """Gli eventi e le zone-giorno di un periodo, già confrontati."""

    dal: date
    al: date
    eventi: list[EventoConfrontato]
    zone: list[ZonaGiorno]
    senza_bollettino: list[date]
    non_letti: list[date]
    #: I comuni colpiti o in avviso, per pericolo e giorno.
    comuni: list[ComuneDelGiorno]


async def raccogli(dal: date | None, al: date | None) -> Raccolta | None:
    """Sola lettura; ``None`` se non c'è un giorno da contare o l'archivio non risponde."""
    ieri = giorno_italiano(datetime.now(UTC)) - timedelta(days=1)
    al = al or ieri - timedelta(days=GIORNI_DI_RACCOLTA)
    if al > ieri:
        raise SystemExit(f"--to arriva al più a ieri ({ieri}): oggi non è finito")
    fatti: list[tuple[RigaVerifica, str, dict[str, object]]] = []
    zone: list[ZonaGiorno] = []
    comuni: list[ComuneDelGiorno] = []
    senza: list[date] = []
    non_letti: list[date] = []
    try:
        async with lifespan_pool():
            dal = dal or await comune_alerts_repo.primo_giorno_previsto()
            if dal is None or dal > al:
                log.error("forecast_vs_bulletin.nessun_giorno", dal=dal, al=al)
                return None
            nomi = await bollettini.nomi()
            if not nomi:
                log.error("forecast_vs_bulletin.archivio_non_letto")
                return None
            per_giorno: dict[date, list[RigaVerifica]] = {}
            for v in await elenca_corrette(
                dal=comune_alerts_repo.day_bounds(dal)[0], al=comune_alerts_repo.day_bounds(al)[1]
            ):
                per_giorno.setdefault(giorno_italiano(v.evento_at), []).append(v)
            for k in range((al - dal).days + 1):
                giorno = dal + timedelta(days=k)
                nome = name_on(nomi, giorno - timedelta(days=1))
                bollettino = await bollettini.scarica(nome) if nome else None
                if bollettino and all(z.valid != giorno for z in bollettino.zones):
                    bollettino = None
                if nome is None:
                    senza.append(giorno)
                elif bollettino is None:
                    non_letti.append(giorno)
                nuovi, sue, suoi = await _leggi_giorno(
                    giorno, per_giorno.get(giorno, []), bollettino
                )
                fatti += nuovi
                zone += sue
                comuni += suoi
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
    return Raccolta(dal, al, eventi, zone, senza, non_letti, comuni)


async def run(dal: date | None, al: date | None) -> int:
    r = await raccogli(dal, al)
    if r is None:
        return 1
    p = bm.protocollo()
    riepiloghi = [riepiloga(h, r.eventi, r.zone, p) for h in HazardType]
    corpo = testo(riepiloghi, r.dal, r.al, r.senza_bollettino, r.non_letti, p)
    md, tabella = scrivi(corpo, disaccordi(r.eventi, r.zone), r.dal, r.al)
    scrivi_metriche(md, metriche(r, riepiloghi))
    log.info(
        "forecast_vs_bulletin.done",
        report=str(md),
        disaccordi=str(tabella),
        eventi=len(r.eventi),
        zone_giorno=len(r.zone),
        inconclusive=[s.hazard.value for s in riepiloghi if not s.sufficiente],
    )
    return 0
