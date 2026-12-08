"""Le proposte del planner: dal piano del modello alla coda, passando dal broker (#870).

:func:`submit` prende l'esito di ``limen_agents.research.propose`` e, per ogni
richiesta, la fa validare dal broker, scarta i doppioni, rispetta il tetto
giornaliero e la registra in ``lab_proposte``. Con ``LAB__PLANNER_ENQUEUE``
spento (default) si ferma lì: l'operatore decide con ``limen lab proposals
accept ID`` o ``reject ID``.
"""

from __future__ import annotations

import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from limen.core import lab_broker
from limen.core.lab import (
    ParametriNonValidiError,
    command_hazard,
    exposure_window,
    overlaps,
    valida,
)
from limen.core.lab_planner import BASELINE
from limen.core.lab_spazio import space_sha256
from limen.core.logging import get_logger
from limen.data.repos import lab_holdout_repo
from limen.data.repos import lab_proposte_repo as repo

if TYPE_CHECKING:
    # Solo per i tipi: ogni processo `limen` costruisce il parser del
    # laboratorio, e il worker non deve caricare il modulo di ricerca.
    from limen_agents.research import ResearchOutcome

log = get_logger(__name__)


@dataclass(slots=True)
class SubmitReport:
    registered: list[int] = field(default_factory=list)
    enqueued: list[int] = field(default_factory=list)
    rejected: list[tuple[str, list[str]]] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    over_budget: int = 0


def _hypothesis(outcome: ResearchOutcome, hid: str) -> dict[str, Any]:
    for h in outcome.plan.hypotheses:
        if h.id == hid:
            return {
                "id": h.id,
                "statement": h.statement,
                "mechanism": h.mechanism,
                "falsified_if": h.falsified_if,
                "evidence": [{"ref": e.ref, "claim": e.claim} for e in h.evidence],
            }
    return {"id": hid}


def enqueue_enabled() -> bool:
    """``LAB__PLANNER_ENQUEUE``: l'unico posto che lo legge, nessun chiamante lo sceglie."""
    from limen.config.settings import get_settings

    return get_settings().lab.planner_enqueue


async def recheck(proposta: repo.Proposta, giorno: date) -> list[str]:
    """Perché oggi la proposta non può più diventare una corsa; vuota se può.

    Parametri ancora validi e finestra fuori da ogni periodo sigillato aperto.
    È il gate di :func:`accept`, e il decisore AI lo legge prima del modello."""
    try:
        valida(proposta.comando, proposta.parametri, [])
    except ParametriNonValidiError as exc:
        return [str(exc)]
    motivi: list[str] = []
    finestra = exposure_window(proposta.comando, proposta.parametri, [], giorno)
    pericolo = command_hazard(proposta.comando, proposta.hazard, [])
    for h in await lab_holdout_repo.open_holdouts():
        if h.hazard_type == pericolo and overlaps(finestra, h.starts_on, h.ends_on):
            motivi.append(f"la finestra tocca il periodo sigillato dal {h.starts_on}")
    return motivi


async def accept(proposta_id: int, *, da: str, today: date | None = None) -> tuple[int | None, str]:
    """La proposta diventa una corsa, se oggi è ancora valida; (esperimento, messaggio).

    Si ricontrolla tutto al momento dell'accettazione: lo spazio può essere
    cambiato, e un periodo sigillato aperto dopo la proposta può coprirne la
    finestra. In quel caso la corsa spenderebbe un tentativo finale: la
    proposta si chiude rifiutata."""
    giorno = today or datetime.now(UTC).date()
    proposta = next((x for x in await repo.lista(1000) if x.id == proposta_id), None)
    if proposta is None or proposta.stato != "proposta":
        return None, "Non è una proposta aperta."
    motivi = await recheck(proposta, giorno)
    if motivi:
        await repo.rifiuta(proposta_id, da="ricontrollo", motivo="; ".join(motivi))
        return None, "Rifiutata: " + "; ".join(motivi)
    eid = await repo.accetta(proposta_id, da=da, priorita=lab_broker.policy().priority)
    if eid is None:
        return None, "Non accettata: la stessa misura è già in coda."
    return eid, f"In coda: esperimento {eid}."


async def submit(
    outcome: ResearchOutcome,
    *,
    hazard: str,
    today: date,
    sealed_from: date | None,
    modello: str | None,
) -> SubmitReport:
    """Ogni richiesta del piano: broker, doppioni, tetto, registro.

    In coda solo con ``LAB__PLANNER_ENQUEUE``, entro ``max_enqueued_per_day``
    (che conta le sole accettazioni del planner)."""
    p = lab_broker.policy()
    # La baseline serve al confronto: non mette mai in coda da sola.
    enqueue = enqueue_enabled() and modello != BASELINE
    report = SubmitReport()
    registrate, accettate = await repo.oggi(baseline=modello == BASELINE)
    for req in outcome.requests:
        ipotesi = _hypothesis(outcome, req.hypothesis)
        if req.hazard != hazard:
            report.rejected.append((req.hypothesis, [f"pericolo {req.hazard}, atteso {hazard}"]))
            continue
        if registrate >= p.max_proposals_per_day:
            report.over_budget += 1
            continue
        run, motivi = lab_broker.broker(req, today=today, sealed_from=sealed_from, p=p)
        if run is None:
            registrate += 1
            await repo.registra_rifiuto(
                hazard,
                asdict(req),
                motivi,
                ipotesi=ipotesi,
                prove=req.evidence,
                spazio_sha256=space_sha256(),
                modello=modello,
            )
            report.rejected.append((req.hypothesis, motivi))
            continue
        nota = await repo.gia_nota(run.identita)
        if nota is not None:
            report.duplicates.append(nota)
            continue
        proposta = await repo.registra(
            run, ipotesi=ipotesi, prove=req.evidence, spazio_sha256=space_sha256(), modello=modello
        )
        if proposta is None:
            report.duplicates.append(run.nome)
            continue
        registrate += 1
        report.registered.append(proposta.id)
        if enqueue and accettate < p.max_enqueued_per_day:
            eid, _ = await accept(proposta.id, da="planner", today=today)
            if eid is not None:
                accettate += 1
                report.enqueued.append(eid)
    log.info(
        "lab.planner.submit",
        hazard=hazard,
        registrate=report.registered,
        in_coda=report.enqueued,
        rifiutate=len(report.rejected),
        doppioni=len(report.duplicates),
        oltre_il_tetto=report.over_budget,
    )
    return report


def _riga(pr: repo.Proposta) -> str:
    motivi = f" — {'; '.join(pr.motivi)}" if pr.motivi else ""
    corsa = f" → esperimento {pr.esperimento_id}" if pr.esperimento_id else ""
    return f"{pr.id:>4}  {pr.stato:<10} {pr.hazard:<9} {pr.nome}{corsa}{motivi}\n"


async def run(args: Any) -> int:
    from limen.data.db import close_pool, init_pool

    await init_pool()
    try:
        if args.proposals_action == "list":
            righe = await repo.lista()
            sys.stdout.write("".join(_riga(x) for x in righe) or "Nessuna proposta.\n")
            return 0
        if args.proposals_action == "accept":
            # L'operatore non ha tetti giornalieri: i tetti valgono per il planner.
            eid, messaggio = await accept(args.id, da=f"operatore: {args.note}")
            sys.stdout.write(messaggio + "\n")
            return 0 if eid else 1
        if args.proposals_action == "reject":
            fatto = await repo.rifiuta(args.id, da="operatore", motivo=args.note)
            sys.stdout.write("Rifiutata.\n" if fatto else "Non è una proposta aperta.\n")
            return 0 if fatto else 1
        return 2
    finally:
        await close_pool()


def add_parser(lab_actions: Any) -> None:
    pr = lab_actions.add_parser(
        "proposals", help="le misure proposte dal planner: list, accept, reject (#870)"
    )
    actions = pr.add_subparsers(dest="proposals_action", required=True)
    actions.add_parser("list", help="le proposte, la più recente prima")
    acc = actions.add_parser("accept", help="la proposta diventa una corsa in coda")
    acc.add_argument("id", type=int)
    acc.add_argument("--note", required=True, help="chi accetta e perché")
    rif = actions.add_parser("reject", help="la proposta si chiude senza corsa")
    rif.add_argument("id", type=int)
    rif.add_argument("--note", required=True, help="perché")


__all__ = ["SubmitReport", "accept", "add_parser", "enqueue_enabled", "recheck", "run", "submit"]
