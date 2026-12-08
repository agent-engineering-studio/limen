"""``limen lab propose-from-failures`` — dagli errori diagnosticati alle misure (#875).

    limen lab propose-from-failures                 # dall'ultimo failure-report del laboratorio
    limen lab propose-from-failures --experiment 41
    limen lab propose-from-failures --dossier reports/failure_report_2026-12-08.json
    limen lab propose-from-failures --enqueue        # le proposte, dentro i tetti del planner

Legge i gruppi di errori (tipo, pericolo, regione, causa) dalle metriche di
un ``failure-report`` corso nel laboratorio, o li ricava da un dossier JSON,
li ordina per conteggio per gravità e propone per ciascuno la misura della
tabella ``config/lab_failure_hypotheses.yaml`` (:mod:`limen.core.lab_failures`).

Per default è un elenco e basta: niente si scrive. ``--enqueue`` registra i
backtest in ``lab_proposte`` (con l'ipotesi, i casi come prove e
``modello = failure-intelligence``) e li mette in coda contando sui tetti
giornalieri del planner (``max_proposals_per_day``, ``max_enqueued_per_day``):
oltre il tetto una proposta resta aperta per l'operatore. I compiti
(caricare un dato, controllare una fonte) non diventano mai una corsa.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from limen.core import lab_broker, lab_failures
from limen.core.lab_spazio import space_sha256
from limen.core.logging import get_logger

log = get_logger(__name__)


class SorgenteMancanteError(LookupError):
    """Nessun failure-report da cui partire."""


@dataclass(slots=True)
class EnqueueReport:
    registered: list[int] = field(default_factory=list)
    enqueued: list[int] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    over_proposal_cap: int = 0
    over_enqueue_cap: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "registered": self.registered,
            "enqueued": self.enqueued,
            "duplicates": self.duplicates,
            "over_proposal_cap": self.over_proposal_cap,
            "left_open_over_enqueue_cap": self.over_enqueue_cap,
        }


def groups_from_dossier(path: Path) -> list[lab_failures.FailureGroup]:
    records = json.loads(path.read_text(encoding="utf-8"))
    return lab_failures.group_failures(records, lab_failures.policy())


async def groups_from_lab(esperimento: int | None) -> tuple[int, list[lab_failures.FailureGroup]]:
    """I gruppi dalle metriche di un failure-report finito: quello chiesto, o il più recente."""
    from limen.data.repos import esperimenti_repo

    finiti = [
        e
        for e in await esperimenti_repo.lista(1000)
        if e.comando == "failure-report" and e.stato == "finito" and e.metriche
    ]
    if esperimento is not None:
        finiti = [e for e in finiti if e.id == esperimento]
    if not finiti:
        raise SorgenteMancanteError(
            "nessun failure-report finito nel laboratorio: "
            "`limen lab add NOME --command failure-report`, o --dossier"
        )
    scelto = max(finiti, key=lambda e: e.id)
    assert scelto.metriche is not None
    groups = [lab_failures.FailureGroup.from_dict(g) for g in scelto.metriche.get("groups", [])]
    return scelto.id, groups


async def sealed_by_hazard() -> dict[str, date | None]:
    """L'inizio del periodo sigillato aperto per pericolo: lì non si rigioca niente."""
    from limen.data.repos import lab_holdout_repo

    out: dict[str, date | None] = {}
    for h in await lab_holdout_repo.open_holdouts():
        prima = out.get(h.hazard_type)
        out[h.hazard_type] = h.starts_on if prima is None else min(prima, h.starts_on)
    return out


async def enqueue(hyps: Sequence[lab_failures.Hypothesis], *, today: date) -> EnqueueReport:
    """I backtest proposti in ``lab_proposte`` e, entro il tetto del planner, in coda.

    Le accettazioni contano come quelle del planner (``deciso_da = planner``):
    il tetto giornaliero di messa in coda è uno solo, chiunque proponga."""
    from limen.cli import lab_proposte
    from limen.data.repos import lab_proposte_repo as repo

    p = lab_broker.policy()
    report = EnqueueReport()
    registrate, accettate = await repo.oggi(baseline=False)
    for h in hyps:
        if h.run is None:
            continue
        if registrate >= p.max_proposals_per_day:
            report.over_proposal_cap += 1
            continue
        nota = await repo.gia_nota(h.run.identita)
        if nota is not None:
            report.duplicates.append(f"{h.run.nome}: {nota}")
            continue
        proposta = await repo.registra(
            h.run,
            ipotesi=h.ipotesi(),
            prove=list(h.evidence),
            spazio_sha256=space_sha256(),
            modello=lab_failures.SOURCE,
        )
        if proposta is None:
            report.duplicates.append(h.run.nome)
            continue
        registrate += 1
        report.registered.append(proposta.id)
        if accettate >= p.max_enqueued_per_day:
            report.over_enqueue_cap.append(proposta.id)
            continue
        eid, _ = await lab_proposte.accept(proposta.id, da="planner", today=today)
        if eid is not None:
            accettate += 1
            report.enqueued.append(eid)
    log.info("lab.errori.accoda", **report.to_dict())
    return report


async def propose(
    *,
    dossier: Path | None,
    esperimento: int | None,
    accoda: bool,
    today: date | None = None,
) -> dict[str, Any]:
    giorno = today or datetime.now(UTC).date()
    if dossier is not None:
        source: dict[str, Any] = {"dossier": str(dossier)}
        groups = groups_from_dossier(dossier)
    else:
        eid, groups = await groups_from_lab(esperimento)
        source = {"experiment": eid}
    hyps = lab_failures.hypotheses(
        groups,
        today=giorno,
        sealed_from=await sealed_by_hazard(),
        p=lab_failures.policy(),
        planner=lab_broker.policy(),
    )
    out: dict[str, Any] = {
        "source": source,
        "groups": len(groups),
        "mode": "enqueue" if accoda else "dry-run",
        "hypotheses": [h.to_dict() for h in hyps],
    }
    if accoda:
        out["enqueue"] = (await enqueue(hyps, today=giorno)).to_dict()
    return out


async def run(args: Any) -> int:
    from limen.data.db import close_pool, init_pool

    await init_pool()
    try:
        out = await propose(
            dossier=Path(args.dossier) if args.dossier else None,
            esperimento=args.esperimento,
            accoda=args.accoda,
        )
    except (SorgenteMancanteError, OSError, ValueError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    finally:
        await close_pool()
    sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2, default=str) + "\n")
    return 0


def add_parser(lab_actions: Any) -> None:
    pr = lab_actions.add_parser(
        "propose-from-failures",
        help="dai gruppi di errori di failure-report alle misure candidate (#875); "
        "solo elenco senza --enqueue",
    )
    src = pr.add_mutually_exclusive_group()
    src.add_argument("--dossier", help="il JSON di un failure-report (un record per caso)")
    src.add_argument(
        "--experiment",
        dest="esperimento",
        type=int,
        help="un failure-report finito nel laboratorio (default: l'ultimo)",
    )
    pr.add_argument(
        "--enqueue",
        dest="accoda",
        action="store_true",
        help="registra i backtest in lab_proposte e li mette in coda entro i tetti del planner",
    )


__all__ = [
    "EnqueueReport",
    "SorgenteMancanteError",
    "add_parser",
    "enqueue",
    "groups_from_dossier",
    "groups_from_lab",
    "propose",
    "run",
    "sealed_by_hazard",
]
