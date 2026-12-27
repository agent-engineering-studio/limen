"""``limen disagreements`` — perché Limen ha sbagliato, caso per caso (#1055, #1056).

La pioggia prevista viene dall'archivio delle corse emesse (``limen weather-archive``), quella
misurata dal radar DPC corretto con i pluviometri (``limen radar-archive``). Un archivio
assente lascia il caso in «non si può dire».

Sola lettura. Parte dagli stessi eventi e dalle stesse zone-giorno di
``limen forecast-vs-bulletin`` e dà a ogni errore di Limen una causa con le regole di
``core/cause_disaccordi.py``. Scrive un riassunto e un CSV in ``LIMEN_REPORTS_DIR``.
"""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from limen.cli import forecast_vs_bulletin as confronto
from limen.cli import provenienza
from limen.config.settings import get_settings
from limen.core import cause_disaccordi as cd
from limen.core.confronto_bollettino import PrevisioneComune, giorno_italiano
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.rapporto_bollettino import GIORNI_DI_RACCOLTA
from limen.integrations.dpc.merging_archive import MergingArchive
from limen.integrations.openmeteo import run_archive

log = get_logger(__name__)

_TIPI = ("evento mancato", "avviso senza evento", "evento non confrontabile")


type Chiave = tuple[HazardType, date, str | int]


def _modello() -> str:
    return get_settings().openmeteo.run_archive_models.split(",")[0].strip()


def pioggia_prevista(
    p: PrevisioneComune, giorno: date, corse: dict[datetime, run_archive.ArchivedRun | None]
) -> float | None:
    if p.calcolata is None or p.lon is None or p.lat is None:
        return None
    quando = cd.corsa_disponibile(p.calcolata, cd.regole(), ogni_ore=run_archive.RUN_STEP_HOURS)
    if quando not in corse:
        corse[quando] = run_archive.read_run(run_archive.archive_root(), _modello(), quando)
    corsa = corse[quando]
    if corsa is None:
        return None
    valori = corsa.nodes.get(run_archive.node_key(run_archive.nearest_node(p.lon, p.lat)))
    if valori is None:
        return None
    inizio = datetime.fromisoformat(corsa.start).replace(tzinfo=UTC)
    return cd.totale({inizio + timedelta(hours=k): v for k, v in enumerate(valori)}, giorno)


def pioggia_misurata(
    comuni: Sequence[PrevisioneComune], giorno: date, radar: MergingArchive
) -> dict[str, float | None]:
    ore = cd.ore_del_giorno(giorno)
    punti = [(p.lon, p.lat) for p in comuni if p.lon is not None and p.lat is not None]
    con_punto = [p.istat for p in comuni if p.lon is not None and p.lat is not None]
    serie = radar.oraria_corretta(punti, ore[0] - timedelta(hours=1), ore[-1]) if punti else {}
    return {
        istat: cd.totale({h: valori[k] for h, valori in serie.items()}, giorno)
        for k, istat in enumerate(con_punto)
    }


def piogge(r: confronto.Raccolta) -> dict[Chiave, cd.Pioggia]:
    """La pioggia di ogni errore di frane e alluvioni, del suo comune più piovoso."""
    noti: dict[tuple[HazardType, date], dict[str, PrevisioneComune]] = {}
    for chiave, p in r.comuni:
        noti.setdefault(chiave, {})[p.istat] = p
    # Per ogni errore, i comuni da guardare: quelli dell'evento, o quelli in avviso della zona.
    casi: dict[Chiave, list[PrevisioneComune]] = {}
    for e in r.eventi:
        giorno = giorno_italiano(e.quando)
        suoi = noti.get((e.hazard, giorno), {})
        if e.hazard is not HazardType.WILDFIRE and e.confrontabile and not e.limen:
            casi[e.hazard, giorno, e.slug] = [
                suoi[c["istat"]] for c in e.esito["limen"]["comuni"] if c["istat"] in suoi
            ]
    for z in r.zone:
        if z.hazard is not HazardType.WILDFIRE and z.limen and not z.evento:
            suoi = noti.get((z.hazard, z.giorno), {})
            casi[z.hazard, z.giorno, z.indice] = [
                p for istat, p in suoi.items() if istat in z.istat and p.avviso
            ]
    cartella = get_settings().radar_archive.cartella
    radar = MergingArchive(Path(cartella)) if cartella else None
    per_giorno: dict[date, dict[str, PrevisioneComune]] = {}
    for (_, giorno, _), comuni in casi.items():
        per_giorno.setdefault(giorno, {}).update({p.istat: p for p in comuni})
    # Una lettura del radar per giorno: i fotogrammi sono gli stessi per tutti i casi.
    misurate = {
        giorno: pioggia_misurata(list(comuni.values()), giorno, radar) if radar else {}
        for giorno, comuni in per_giorno.items()
    }
    corse: dict[datetime, run_archive.ArchivedRun | None] = {}
    return {
        chiave: cd.del_piu_piovoso(
            {
                p.istat: cd.Pioggia(
                    prevista=pioggia_prevista(p, chiave[1], corse),
                    misurata=misurate[chiave[1]].get(p.istat),
                )
                for p in comuni
            }
        )
        for chiave, comuni in casi.items()
    }


def _mm(x: float | None) -> str:
    return "" if x is None else f"{x:.1f}"


def testo(errori: Sequence[cd.Errore], r: confronto.Raccolta) -> str:
    conta = Counter((e.causa, e.tipo) for e in errori)
    ignoti = sum(e.tipo == _TIPI[2] for e in errori)
    misurate = sum(z.limen is not None for z in r.zone)
    da_pioggia = [e for e in errori if e.tipo != _TIPI[2] and e.hazard is not HazardType.WILDFIRE]
    con_pioggia = sum(
        e.pioggia.prevista is not None and e.pioggia.misurata is not None for e in da_pioggia
    )
    return "\n".join(
        [
            "# Perché Limen ha sbagliato",
            "",
            f"Giorni: **{r.dal} → {r.al}**. Errori: {len(errori) - ignoti}. "
            f"Eventi non confrontabili, a parte: {ignoti}.",
            "",
            f"Che cosa si è potuto guardare: {misurate} zone-giorno misurate su {len(r.zone)}; "
            f"giorni senza bollettino: {len(r.senza_bollettino)}, non letti per un guasto: "
            f"{len(r.non_letti)}. In quei giorni gli avvisi senza evento non si vedono, "
            "neanche per gli incendi.",
            "",
            f"Errori di frane e alluvioni con pioggia prevista e misurata: {con_pioggia} su "
            f"{len(da_pioggia)}. Senza, la causa di solito è «non si può dire».",
            "",
            "Le regole sono fissate prima di vedere i casi. Questa è una misura: niente cambia "
            "e niente parte da solo.",
            "",
            "| Causa | Eventi mancati | Avvisi senza evento | Eventi non confrontabili | Seguito |",
            "|---|---|---|---|---|",
            *(
                f"| {c} | {' | '.join(str(conta[c, t]) for t in _TIPI)} | {cd.SEGUITO[c]} |"
                for c in cd.Causa
            ),
            "",
            "## Limiti",
            "",
            f"- Pioggia prevista: modello `{_modello()}` a 0,25°, circa 25 km, dall'ultima corsa "
            "che Limen poteva avere. Può differire dal numero visto dal motore.",
            "- Pioggia misurata: radar della Protezione Civile corretto con i pluviometri, nel "
            "centro del comune. Le ore senza la correzione non contano come misurate. Un "
            "temporale su un'altra parte del comune può sfuggire.",
            "- Conta la pioggia del solo giorno, dalle 00 alle 24: per frane e fiumi pesa anche "
            "quella dei giorni prima, e Limen a +24 ore guarda un'ora sola.",
            "- Con più comuni vale il più piovoso. Se in uno manca anche una sola ora, non si sa.",
            "- Un avviso senza evento è una zona di allerta in un giorno, non un comune.",
            "- Più spesso una zona è in avviso, più «luogo o giorno sbagliato» può uscire a caso.",
            "- Il primo e l'ultimo giorno del periodo non vedono quello accanto, fuori periodo.",
            "- Una zona senza una misura completa non conta fra gli avvisi. Accanto a un evento "
            "mancato impedisce di escludere il luogo sbagliato: il caso è «non si può dire».",
            "- «Luogo sbagliato»: Limen avvisava un altro comune della stessa zona, o una zona "
            "confinante. Una zona ha decine di comuni: può voler dire anche molti chilometri.",
            "- Uno sbaglio di luogo o di giorno può contare due volte: come evento mancato e "
            "come avviso senza evento.",
            f"- Un evento può entrare nel registro fino a {GIORNI_DI_RACCOLTA} giorni "
            "dopo: più vicino a oggi, gli avvisi senza evento sono provvisori.",
        ]
    )


def scrivi(errori: Sequence[cd.Errore], r: confronto.Raccolta) -> tuple[Path, Path]:
    confronto.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    md = confronto.REPORTS_DIR / f"cause_disaccordi_{r.dal}_{r.al}.md"
    tabella = md.with_suffix(".csv")
    with tabella.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            (
                "pericolo",
                "tipo",
                "giorno",
                "luogo",
                "slug",
                "causa",
                "seguito",
                "prevista_mm",
                "misurata_mm",
            )
        )
        w.writerows(
            (
                e.hazard.value,
                e.tipo,
                e.giorno,
                e.luogo,
                e.slug,
                e.causa,
                e.seguito,
                _mm(e.pioggia.prevista),
                _mm(e.pioggia.misurata),
            )
            for e in errori
        )
    return provenienza.scrivi_report(md, testo(errori, r)), tabella


async def run(dal: date | None, al: date | None) -> int:
    r = await confronto.raccogli(dal, al)
    if r is None:
        return 1
    errori = cd.errori(r.eventi, r.zone, cd.regole(), piogge(r))
    md, tabella = scrivi(errori, r)
    confronto.scrivi_metriche(
        md,
        {
            # Una misura senza cancello: dice le cause, non se Limen va bene.
            "outcome": "inconclusive" if not errori else "GO",
            "from": r.dal,
            "to": r.al,
            "errors": sum(e.causa is not cd.Causa.DATO_MANCANTE for e in errori),
            "not_comparable": sum(e.causa is cd.Causa.DATO_MANCANTE for e in errori),
            # Un dato mancante non è una causa: non porta a una proposta.
            "explained_errors": sum(
                e.causa not in (cd.Causa.NON_SI_SA, cd.Causa.DATO_MANCANTE) for e in errori
            ),
            "causes": dict(Counter(str(e.causa) for e in errori)),
        },
    )
    log.info(
        "disagreements.done",
        report=str(md),
        casi=str(tabella),
        cause=dict(Counter(str(e.causa) for e in errori)),
    )
    return 0
