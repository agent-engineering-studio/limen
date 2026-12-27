"""``limen quality-check`` — uno dei sei controlli che si ripetono senza fine (#1048).

Quale, lo dice ``LIMEN_QUALITY_CHECK_NAME``. Sola lettura: scrive un report e le sue
metriche in ``LIMEN_REPORTS_DIR``, e non cambia soglie, punteggi né allerte. L'esito è
``GO`` se la misura è riuscita, non se il risultato è buono: questi controlli non
promuovono e non bocciano niente.
"""

from __future__ import annotations

import os
import sys
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from limen.cli import disagreements
from limen.cli import forecast_vs_bulletin as confronto
from limen.cli.provenienza import scrivi_report
from limen.config.catalogo_dati import VoceDato, carica_catalogo
from limen.config.settings import get_settings
from limen.core import quality_checks as qc
from limen.core.confronto_bollettino import ROMA, PrevisioneComune, giorno_italiano
from limen.core.failure_intelligence import class_cutoff
from limen.core.models.hazard import HazardType
from limen.core.scoring.regional_thresholds import load_hazard_thresholds
from limen.data.db import lifespan_pool
from limen.data.repos import comune_alerts_repo, quality_checks_repo, verifiche_eventi_repo
from limen.integrations.dpc.merging_archive import MergingArchive
from limen.integrations.openmeteo import run_archive

NAME_ENV = "LIMEN_QUALITY_CHECK_NAME"
#: I giorni che ogni controllo guarda all'indietro, da ieri.
_WEEK, _SIGNAL_DAYS, _ALERT_DAYS, _CLASS_DAYS = 7, 30, 28, 365
#: A 72 ore esce sempre «non misurato»: l'archivio tiene 72 ore per corsa, il giorno non è intero.
_LEADS_H = (24, 48, 72)
#: Le voci del catalogo che non passano dal bootstrap, e il loro nome in `dataset_versions`.
_ARCHIVES = {"firms_storico": "firms_archive", "perimetri_effis": "fire_perimeters"}
_CLASSES = {
    "below_moderate": "sotto Moderato",
    "moderate": "Moderato",
    "high": "Alto",
    "veryhigh": "Molto alto",
    "not_measured": "non misurata",
}

type Report = tuple[list[str], dict[str, Any], bool]


def table(rows: Sequence[Mapping[str, Any]], columns: Mapping[str, str]) -> list[str]:
    def cell(x: Any) -> str:
        if x is None:
            return "non misurato"
        return f"{x:.1f}" if isinstance(x, float) else str(x)

    return [
        "| " + " | ".join(columns.values()) + " |",
        "|" + "---|" * len(columns),
        *("| " + " | ".join(cell(r[k]) for k in columns) + " |" for r in rows),
        "",
    ]


async def _events(hazard: HazardType | None = None) -> list[tuple[str, date, Sequence[str]]]:
    return [
        (v.hazard.value, giorno_italiano(v.evento_at), v.comuni)
        for v in await verifiche_eventi_repo.elenca_corrette()
        if hazard is None or v.hazard is hazard
    ]


async def _rain(
    today: date, days: int, sample: int | None = None
) -> tuple[list[qc.RainPair], list[date] | None]:
    """La pioggia prevista e misurata dei comuni, e i giorni che hanno tutte e due;
    ``None`` se uno dei due archivi non c'è."""
    folder = get_settings().radar_archive.cartella
    rows = await quality_checks_repo.comuni()
    if sample is not None:
        rows = rows[:: max(1, len(rows) // sample)]
    radar = MergingArchive(Path(folder)) if folder else None
    pairs: list[qc.RainPair] = []
    both: list[date] = []
    runs: dict[datetime, run_archive.ArchivedRun | None] = {}
    for back in range(days, 0, -1):
        day = today - timedelta(days=back)
        begins = datetime.combine(day, time(), tzinfo=ROMA)
        by_lead = {
            lead: [
                PrevisioneComune(
                    istat=r["istat_code"],
                    nome=r["name"],
                    lon=r["lon"],
                    lat=r["lat"],
                    valore=None,
                    soglia=None,
                    avviso=None,
                    calcolata=begins - timedelta(hours=lead - 24),
                    regione=r["region"],
                )
                for r in rows
            ]
            for lead in _LEADS_H
        }
        measured = disagreements.pioggia_misurata(by_lead[24], day, radar) if radar else {}
        mine = [
            qc.RainPair(
                p.regione or "",
                lead,
                day,
                disagreements.pioggia_prevista(p, day, runs),
                measured.get(p.istat),
            )
            for lead, places in by_lead.items()
            for p in places
        ]
        pairs += mine
        if any(p.forecast is not None and p.measured is not None for p in mine):
            both.append(day)
    archives = radar is not None and run_archive.archive_root().is_dir()
    return pairs, both if archives else None


async def forecast_consistency(today: date) -> Report:
    rows = qc.forecast_consistency(
        await quality_checks_repo.day_pairs(today - timedelta(days=_WEEK), today)
    )
    # Quanti giorni hanno la pioggia da confrontare: lo aspetta il controllo `rain_bias`.
    _, rain_days = await _rain(today, 2 * _WEEK, sample=40)
    text = [
        "Per ogni giorno finito: i comuni in allerta nella previsione del giorno prima e nel "
        "calcolo del giorno stesso. La previsione guarda un'ora, il calcolo tutto il giorno: "
        "una piccola differenza è attesa.",
        "",
        *table(
            rows,
            {
                "hazard": "Pericolo",
                "day": "Giorno",
                "both": "In tutti e due",
                "only_forecast": "Solo previsti",
                "only_day": "Solo nel giorno",
                "neither": "In nessuno",
                "not_measured": "Non confrontabili",
            },
        ),
    ]
    measured = any(r["both"] + r["only_forecast"] + r["only_day"] + r["neither"] for r in rows)
    return (
        text,
        {"rows": rows, "rain_days": None if rain_days is None else len(rain_days)},
        measured,
    )


async def missed_events(today: date) -> Report:
    since = today - timedelta(days=_SIGNAL_DAYS)
    signals, last = await quality_checks_repo.signals(since)
    missed = qc.missed_events(signals, await _events())
    kinds = Counter(s.kind for s in missed)
    found = any(last.values())
    names = {"rain": "pioggia rara", "fire": "incendio", "water": "acqua dal satellite"}
    text = [
        f"Segnali degli ultimi {_SIGNAL_DAYS} giorni senza un evento nel registro, nello stesso "
        "comune, a un giorno al più. Un segnale non è un evento: dice dove cercare una notizia.",
        "",
        "Ultimo dato nel database: "
        + ", ".join(f"{names[k]} {'nessuno' if d is None else d}" for k, d in last.items())
        + ".",
        "",
        *table(
            [
                {"day": s.day, "place": s.place, "kind": names[s.kind], "detail": s.detail}
                for s in missed[: qc.SHOWN]
            ],
            {"day": "Giorno", "place": "Comune", "kind": "Segnale", "detail": "Misura"},
        ),
        f"In tutto {len(missed)} su {len(signals)} segnali."
        if found
        else "Non misurato: nel database non c'è nessun segnale.",
    ]
    return (
        text,
        {
            "signals": len(signals) if found else None,
            "without_event": len(missed) if found else None,
            "by_kind": {k: None if d is None else kinds[k] for k, d in last.items()},
            "last_data": {k: None if d is None else d.isoformat() for k, d in last.items()},
        },
        found,
    )


async def rain_bias(today: date) -> Report:
    pairs, days = await _rain(today, _WEEK)
    rows = qc.rain_bias(pairs)
    text = [
        f"La pioggia prevista e quella misurata dal radar DPC corretto con i pluviometri, negli "
        f"ultimi {_WEEK} giorni ({len(days or [])} con entrambe). Media dei millimetri al giorno "
        "sul punto di ogni comune. Un numero negativo: ne è caduta più del previsto.",
        "",
        *table(
            rows,
            {
                "region": "Regione",
                "lead_h": "Anticipo (h)",
                "comune_days": "Comuni-giorno",
                "not_measured": "Non misurati",
                "forecast_mm": "Prevista",
                "measured_mm": "Misurata",
                "difference_mm": "Differenza",
            },
        ),
        "A 72 ore non si misura: l'archivio tiene 72 ore di ogni corsa, e il terzo giorno "
        "non è intero.",
    ]
    return text, {"rows": rows, "days": None if days is None else len(days)}, bool(days)


async def class_reliability(today: date) -> Report:
    start = today - timedelta(days=_CLASS_DAYS)
    text = [
        "Quanti eventi veri ogni mille comuni-giorno, per la classe prevista il giorno prima. "
        "Se le classi dicono il vero, il numero cresce dalla più bassa alla più alta.",
        "",
    ]
    out: dict[str, Any] = {}
    for hazard in HazardType:
        thresholds = load_hazard_thresholds(hazard)
        rows = qc.class_reliability(
            [
                (r["istat_code"], r["day"], r["value"], r["measured"])
                for r in await quality_checks_repo.forecast_values(hazard, start, today)
            ],
            {(istat, day) for _, day, places in await _events(hazard) for istat in places},
            [(c.lower(), class_cutoff(thresholds, c)) for c in ("Moderate", "High", "VeryHigh")],
        )
        out[hazard.value] = rows
        text += [
            f"## {confronto.NOMI[hazard]}",
            "",
            *table(
                [{**r, "class": _CLASSES[r["class"]]} for r in rows],
                {
                    "class": "Classe prevista",
                    "comune_days": "Comuni-giorno",
                    "events": "Con un evento",
                    "per_thousand": "Ogni mille",
                },
            ),
        ]
    return text, {"hazards": out}, any(r["events"] for rows in out.values() for r in rows)


async def constant_alerts(today: date) -> Report:
    start = today - timedelta(days=qc.ALERT_WINDOW_DAYS)
    names = {r["istat_code"]: f"{r['name']} ({r['region']})" for r in await _comuni()}
    text = [
        f"I comuni in allerta in ogni giorno misurato degli ultimi {qc.ALERT_WINDOW_DAYS}, senza "
        f"un evento noto. Con meno di {_ALERT_DAYS} giorni misurati un comune non si giudica. "
        "Un'allerta che non si spegne mai non dice niente: di solito è un dato del territorio.",
        "",
    ]
    out: dict[str, Any] = {}
    any_judged = False
    for hazard in HazardType:
        rows = await quality_checks_repo.observed_days(hazard, start, today)
        with_event = {c for _, day, places in await _events(hazard) if day >= start for c in places}
        found, judged, unjudged = qc.constant_alerts(
            ((r["istat_code"], r["day"], r["alert"]) for r in rows), with_event, days=_ALERT_DAYS
        )
        any_judged |= judged > 0
        out[hazard.value] = {
            "constant": len(found) if judged else None,
            "judged": judged,
            "not_judged": unjudged,
        }
        shown = [names.get(i, i) for i in found[: qc.SHOWN]]
        text += [
            f"## {confronto.NOMI[hazard]}: {len(found) if judged else 'non misurato'}",
            "",
            f"Comuni giudicati: {judged}. Non giudicati: {unjudged}.",
            "",
            *(f"- {n}" for n in shown),
            "",
        ]
    return text, {"comuni": out}, any_judged


async def _comuni() -> list[Any]:
    return await quality_checks_repo.comuni()


async def territory_age(today: date) -> Report:
    steps = await quality_checks_repo.loaded_steps()

    def loaded(v: VoceDato) -> date | None:
        return steps.get(v.bootstrap_step or _ARCHIVES.get(v.id, v.id))

    rows = qc.territory_age(
        [
            qc.Layer(
                v.id,
                v.nome,
                v.fonte,
                v.url,
                loaded(v),
            )
            for v in carica_catalogo().voci
            if v.nel_punteggio
        ],
        today,
    )
    text = [
        "Quando è stato caricato ogni dato del territorio che entra nel punteggio. L'edizione è "
        "scritta nella fonte. Se ne esiste una più nuova **non è verificato**: le fonti non lo "
        "dicono in un formato che si legga da solo, va guardato alla pagina indicata.",
        "",
        *table(
            [{**r, "url": r["url"] or "—"} for r in rows],
            {
                "name": "Dato",
                "source": "Fonte ed edizione",
                "loaded": "Caricato il",
                "age_days": "Giorni fa",
                "newer_edition": "Edizione più nuova",
                "url": "Dove guardare",
            },
        ),
    ]
    return text, {"layers": rows}, any(r["loaded"] for r in rows)


CHECKS: dict[str, tuple[str, Callable[[date], Awaitable[Report]]]] = {
    "forecast_consistency": ("La previsione contro il calcolo del giorno", forecast_consistency),
    "missed_events": ("Eventi che ci sfuggono", missed_events),
    "rain_bias": ("Pioggia prevista contro pioggia misurata", rain_bias),
    "class_reliability": ("Le classi dicono il vero?", class_reliability),
    "constant_alerts": ("Comuni sempre in allerta", constant_alerts),
    "territory_age": ("Dati del territorio invecchiati", territory_age),
}


async def run() -> int:
    name = os.getenv(NAME_ENV, "")
    if name not in CHECKS:
        sys.stderr.write(f"{NAME_ENV}: uno fra {', '.join(CHECKS)}\n")
        return 2
    title, check = CHECKS[name]
    today = comune_alerts_repo.rome_today()
    async with lifespan_pool():
        text, metrics, measured = await check(today)
    confronto.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    md = confronto.REPORTS_DIR / f"quality_{name}_{today}.md"
    head = [f"# {title}", "", f"{today}. Questa è una misura: nessuna soglia cambia.", ""]
    scrivi_report(md, "\n".join(head + text))
    confronto.scrivi_metriche(
        md, {"outcome": "GO" if measured else "inconclusive", "check": name, **metrics}
    )
    sys.stdout.write(f"{md}\n")
    return 0


__all__ = ["CHECKS", "NAME_ENV", "run", "table"]
