"""Le proposte del planner: dal piano del modello alla coda, passando dal broker (#870).

:func:`submit` prende l'esito di ``limen_agents.research.propose`` e, per ogni
richiesta, la fa validare dal broker, scarta i doppioni, rispetta il tetto
giornaliero e la registra in ``lab_proposte``. Con ``LAB__PLANNER_ENQUEUE``
spento (default) si ferma lì: l'operatore decide con ``limen lab proposte
accetta ID`` o ``rifiuta ID``.
"""

from __future__ import annotations

import sys
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from limen_agents.research import ResearchOutcome

from limen.core import lab_broker
from limen.core.lab_spazio import space_sha256
from limen.core.logging import get_logger
from limen.data.repos import lab_proposte_repo as repo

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


async def submit(
    outcome: ResearchOutcome,
    *,
    hazard: str,
    today: date,
    sealed_from: date | None,
    modello: str | None,
    enqueue: bool,
) -> SubmitReport:
    """Ogni richiesta del piano: broker, doppioni, tetto, registro; in coda solo con ``enqueue``."""
    p = lab_broker.policy()
    report = SubmitReport()
    registrate, accettate = await repo.oggi()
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
            eid = await repo.accetta(proposta.id, da="planner", priorita=p.priority)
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
        if args.proposte_action == "lista":
            righe = await repo.lista()
            sys.stdout.write("".join(_riga(x) for x in righe) or "Nessuna proposta.\n")
            return 0
        if args.proposte_action == "accetta":
            eid = await repo.accetta(
                args.id, da=f"operatore: {args.nota}", priorita=lab_broker.policy().priority
            )
            sys.stdout.write(
                f"In coda: esperimento {eid}.\n"
                if eid
                else "Non è una proposta aperta, o la stessa misura è già in coda.\n"
            )
            return 0 if eid else 1
        if args.proposte_action == "rifiuta":
            fatto = await repo.rifiuta(args.id, da="operatore", motivo=args.nota)
            sys.stdout.write("Rifiutata.\n" if fatto else "Non è una proposta aperta.\n")
            return 0 if fatto else 1
        return 2
    finally:
        await close_pool()


def add_parser(lab_actions: Any) -> None:
    pr = lab_actions.add_parser(
        "proposte", help="le misure proposte dal planner: lista, accetta, rifiuta (#870)"
    )
    actions = pr.add_subparsers(dest="proposte_action", required=True)
    actions.add_parser("lista", help="le proposte, la più recente prima")
    acc = actions.add_parser("accetta", help="la proposta diventa una corsa in coda")
    acc.add_argument("id", type=int)
    acc.add_argument("--nota", required=True, help="chi accetta e perché")
    rif = actions.add_parser("rifiuta", help="la proposta si chiude senza corsa")
    rif.add_argument("id", type=int)
    rif.add_argument("--nota", required=True, help="perché")


__all__ = ["SubmitReport", "add_parser", "run", "submit"]
