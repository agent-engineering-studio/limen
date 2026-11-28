"""L'esito di una verifica dalla misura di ``anticipo.sql``: le regole del §5
della skill ``limen-fact-check``, in codice, perché la raccolta quotidiana e
il fact check a mano decidano allo stesso modo.

Il fondo è il punto: dove un comune sta in Moderato tutti i giorni, una
previsione Moderata è lo sfondo e non un segnale (Melito, 10 ottobre 2026: 71
ore di «anticipo» che erano solo il terreno).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from limen_core.verification import (
    BACKGROUND_SPAN,
    MIN_LEAD_HOURS,
    EventRecord,
    Outcome,
    Run,
    event_outcome,
    lead_above_background,
)

#: Sotto queste ore un'allerta non dà il tempo di fare niente.
ANTICIPO_MINIMO_ORE = MIN_LEAD_HOURS
#: Il fondo di `anticipo.sql` parte 10 giorni prima dell'evento: con uno
#: storico più corto la classe di fondo è letta su un pezzo solo, e un fondo
#: sottostimato fa passare per anticipo lo sfondo.
INIZIO_FONDO = BACKGROUND_SPAN

_ESITO = {
    "not_verifiable": "non_verificabile",
    "ahead": "anticipata",
    "same_time": "contemporanea",
    "missed": "mancata",
}


def _ora(v: str | None) -> datetime | None:
    return None if v is None else datetime.fromisoformat(v)


def record(misura: dict[str, Any]) -> EventRecord:
    """La misura di ``anticipo.sql`` (chiavi italiane) come la legge limen-core.

    Una chiave assente resta «non registrata» (``None``): una misura congelata
    prima che la query la scrivesse non si declassa.
    """
    return EventRecord(
        event=datetime.fromisoformat(misura["evento"]),
        history_from=_ora(misura.get("storico_dal")),
        background=misura.get("fondo_classe_max"),
        forecast_max=misura.get("classe_prevista_max"),
        runs=[
            Run(datetime.fromisoformat(c["run_at"]), c.get("classe") or "None")
            for c in misura.get("corse") or []
        ],
        # Conta solo se ce n'è almeno una: è così che il §5 la legge.
        cells=1 if misura.get("celle") else 0,
        partitions_from=_ora(misura.get("partizioni_dal")),
        hazard_assessed=misura.get("pericolo_valutato"),
        background_assessed=misura.get("fondo_valutato"),
        forecast_assessed=misura.get("previsione_valutata"),
        now_max=misura.get("adesso_classe_max"),
        now_first_moderate=_ora(misura.get("adesso_primo_moderato")),
        now_measured=bool(misura.get("adesso_misurato")),
        now_unmeasured=bool(misura.get("adesso_non_misurato")),
    )


def anticipo_sopra_fondo(misura: dict[str, Any]) -> tuple[float, str] | None:
    """Le ore fra la prima corsa con una classe **sopra** il fondo e l'evento,
    e la classe più alta fra quelle corse; ``None`` se nessuna lo supera.

    ``limen_core.verification.lead_above_background``: con un fondo Alto, un
    Alto previsto 72 h prima e un Molto alto arrivato 20 h prima sono un
    anticipo di 20 ore, non di 72.
    """
    return lead_above_background(record(misura))


def _motivo(o: Outcome, r: EventRecord) -> str:
    return {
        "before_history": "evento prima dello storico delle previsioni",
        "background_gone": "il fondo dei giorni prima non è più nello storico",
        "no_cells": "comune senza celle valutate",
        "hazard_not_assessed": "il pericolo non è stato valutato nei giorni prima",
        "background_not_assessed": "il fondo dei giorni prima non è stato valutato",
        "weather_missing": "dato meteo mancante nelle ore prima",
        "ahead_of_background": (
            f"{o.level} previsto {o.lead_hours or 0:.0f} h prima, sopra un fondo {r.background}"
        ),
        "sweep_rose": f"lo sweep orario era salito a {o.level} prima dell'evento",
        "no_forecast_run": "nessuna corsa previsionale riuscita puntava all'evento",
        "below_background": f"previsione massima {r.forecast_max}, fondo {r.background}",
    }[o.reason]


def esito(misura: dict[str, Any]) -> tuple[str, str]:
    """``(esito, motivo)``: ``non_verificabile``, ``anticipata``,
    ``contemporanea`` o ``mancata``, nell'ordine del §5.

    ``limen_core.verification.event_outcome``; i motivi restano le frasi
    italiane che il registro delle verifiche salva.
    """
    r = record(misura)
    o = event_outcome(r)
    return _ESITO[o.verdict], _motivo(o, r)


__all__ = ["ANTICIPO_MINIMO_ORE", "INIZIO_FONDO", "anticipo_sopra_fondo", "esito", "record"]
