"""``limen campaign-report`` — le campagne a più fedeltà e halving contro random (#876).

Per ogni campagna (``lab_campaigns``): budget previsto e speso, candidati,
candidati fermati prima del gradino pieno (e perché), candidato scelto con il
suo punteggio. Quando su una manopola sono finite sia la campagna halving sia
quella random, il confronto allo stesso budget: qualità del candidato scelto e
ore di laboratorio. Senza la coppia finita l'esito è ``inconclusive`` con
l'avanzamento; la tolleranza è in ``config/lab_checks.yaml``.

In sola lettura: niente si mette in coda, niente si decide. Nessuna variabile.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from limen_ml import fidelity as fi

from limen.cli import provenienza
from limen.cli.benchmark import REPORTS_DIR
from limen.core import lab_campaign
from limen.core import lab_checks as lc
from limen.core.logging import get_logger
from limen.data.db import acquire, lifespan_pool
from limen.data.repos import lab_campaigns_repo as repo

log = get_logger(__name__)

#: Quante campagne si leggono, dalla più recente.
_LIMITE = 200

_ESITO = {"GO": "**GO**", "NO-GO": "**NO-GO**", "inconclusive": "**inconcludente**"}


def facts(row: repo.CampaignRow, runs: Sequence[repo.CampaignRun]) -> lc.CampaignFacts:
    """Pure: dalla riga e dalle sue corse quello che il report confronta."""
    sh = fi.SuccessiveHalving.resume(lab_campaign.ladder_from_dict(row.ladder), row.state)
    score = None
    if row.selected is not None and row.selected_on is not None:
        score = sh.scores(row.selected_on).get(row.selected)
    budget = row.state.get("budget")
    return lc.CampaignFacts(
        id=row.id,
        hazard=row.hazard,
        knob=row.knob,
        strategy=row.strategy,
        status=row.status,
        budget_hours=float(budget) if budget is not None else None,
        spent_hours=row.spent_hours,
        # Le corse riusate contano nel budget della politica, non nelle ore di laboratorio.
        lab_hours=sum((r.seconds or 0.0) for r in runs if not r.reused) / 3600,
        candidates=len(row.candidates),
        stops={c: s.reason for c, s in sh.stops().items()},
        selected=row.selected,
        selected_on=row.selected_on,
        score=score,
        updated_at=row.updated_at,
    )


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def report_body(m: dict[str, Any]) -> str:
    lines = [
        "# Report delle campagne · halving contro random",
        "",
        f"Esito: {_ESITO[m['outcome']]}"
        + (f" — {'; '.join(m['reasons'])}" if m["reasons"] else ""),
        "",
    ]
    if not m["campaigns"]:
        lines += ["Nessuna campagna registrata.", ""]
        return "\n".join(lines)
    lines += [
        "| id | pericolo | manopola | strategia | stato | ore spese / budget | ore di lab "
        "| candidati | fermati prima | scelto | punteggio |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in m["campaigns"]:
        budget = "—" if c["budget_hours"] is None else f"{c['budget_hours']:g}"
        scelto = "—" if c["selected"] is None else f"{c['selected']} su {c['selected_on']}"
        lines.append(
            f"| {c['id']} | {c['hazard']} | {c['knob']} | {c['strategy']} | {c['status']} "
            f"| {c['spent_hours']:g} / {budget} | {c['lab_hours']:g} | {c['candidates']} "
            f"| {c['stopped_early']} | {scelto} | {_pct(c['score'])} |"
        )
    lines += ["", "## Halving contro random, allo stesso budget", ""]
    for k in m["comparisons"]:
        head = f"- {k['hazard']} · {k['knob']}: {_ESITO[k['outcome']]}"
        if "halving_score" in k:
            lines.append(
                f"{head} — halving {_pct(k['halving_score'])} in {k['halving_hours']:g} h "
                f"di laboratorio, random {_pct(k['random_score'])} in {k['random_hours']:g} h"
            )
        elif "progress" in k:
            stato = ", ".join(
                f"{p['strategy']} {p['status']} {p['spent_hours']:g}/"
                f"{'—' if p['budget_hours'] is None else format(p['budget_hours'], 'g')} h"
                for p in k["progress"]
            )
            lines.append(f"{head} — avanzamento: {stato}")
        else:
            lines.append(f"{head} — {k.get('reason', '')}")
    lines.append("")
    return "\n".join(lines)


async def run() -> int:
    cfg = lc.config().campaign_report
    async with lifespan_pool():
        rows = await repo.listing(_LIMITE)
        tutti: list[lc.CampaignFacts] = []
        async with acquire() as conn:
            for row in rows:
                tutti.append(facts(row, await repo.runs(row.id, conn)))
    comparisons, verdict = lc.campaign_comparisons(tutti, cfg)
    metrics: dict[str, Any] = {
        "outcome": verdict.outcome,
        "reasons": list(verdict.reasons),
        # `gate.outcome`: il gate che il decisore AI legge (`lab_review.declares_gate`).
        "gate": {
            "outcome": verdict.outcome,
            "reasons": list(verdict.reasons),
            **cfg.model_dump(),
        },
        "campaigns": [lc.campaign_summary(c) for c in sorted(tutti, key=lambda c: c.id)],
        "comparisons": comparisons,
    }
    name = f"campaign_report_{datetime.now(UTC):%Y%m%d}"
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / f"{name}.metriche.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(REPORTS_DIR / f"{name}.md", report_body(metrics))
    log.info("campaign_report.done", outcome=verdict.outcome, report=str(report))
    return 0


__all__ = ["facts", "report_body", "run"]
