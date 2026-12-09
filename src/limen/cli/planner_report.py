"""``limen planner-report`` — il planner AI contro la baseline senza AI (#870).

Dalle sessioni del planner (``lab_planner_sessions``), dalle proposte
(``lab_proposte``, con la baseline a parte) e dalle decisioni del decisore AI
sulle proposte: sessioni per esito, proposte chieste, registrate, rifiutate,
doppie e oltre il tetto, violazioni del contratto, e come il decisore le ha
giudicate («utile» = accettata). Del consumo dei modelli escono solo i token.

L'esito è ``inconclusive`` finché il modello non ha almeno
``planner_report.min_ok_sessions`` sessioni con esito ``ok``
(``config/lab_checks.yaml``); poi un verdetto riassuntivo contro la baseline.

Variabile: ``LIMEN_PLANNER_REPORT_DAYS`` — solo gli ultimi N giorni (default: tutto).
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from limen.cli import provenienza
from limen.cli.benchmark import REPORTS_DIR
from limen.core import lab_checks as lc
from limen.core.logging import get_logger
from limen.data.db import lifespan_pool
from limen.data.repos import lab_ai_decisions_repo, lab_planner_sessions_repo

log = get_logger(__name__)

#: Le sessioni da sempre: la tabella nasce con la migrazione 114 (dicembre 2026).
_DA_SEMPRE = datetime(2000, 1, 1, tzinfo=UTC)

_ESITI = {"ok": "ok", "fallback": "fuori contratto", "call_error": "errore", "skipped": "saltata"}
_ESITO = {"GO": "**GO**", "NO-GO": "**NO-GO**", "inconclusive": "**inconcludente**"}


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.0%}"


def tokens_only(spend: dict[str, Any]) -> dict[str, int]:
    """Pure: del consumo del planner restano chiamate e token, mai dollari."""
    return {k: int(spend[k]) for k in ("llm_calls", "input_tokens", "output_tokens")}


def report_body(m: dict[str, Any]) -> str:
    v = m["verdict"]
    lines = [
        "# Report del planner · modello contro baseline",
        "",
        f"Dal {m['since'] or 'primo giorno'} · esito {_ESITO[v['outcome']]}"
        + (f" — {'; '.join(v['reasons'])}" if v["reasons"] else ""),
        "",
        "| | modello | baseline |",
        "|---|---|---|",
    ]
    mo, ba = m["model"], m["baseline"]
    esiti = sorted(set(mo["by_outcome"]) | set(ba["by_outcome"]))
    righe: list[tuple[str, Any, Any]] = [("sessioni", mo["sessions"], ba["sessions"])]
    righe += [
        (f"· {_ESITI.get(e, e)}", mo["by_outcome"].get(e, 0), ba["by_outcome"].get(e, 0))
        for e in esiti
    ]
    righe += [
        ("proposte chieste", mo["requests"], ba["requests"]),
        ("registrate", mo["registered"], ba["registered"]),
        ("rifiutate dal broker", mo["rejected"], ba["rejected"]),
        ("doppie", mo["duplicates"], ba["duplicates"]),
        ("oltre il tetto", mo["over_cap"], ba["over_cap"]),
        ("violazioni del contratto", mo["contract_violations"], ba["contract_violations"]),
        ("proposte valide", mo["valid_proposals"], ba["valid_proposals"]),
        ("accettate (utili)", mo["accepted"], ba["accepted"]),
        ("quota accettata", _pct(mo["acceptance_rate"]), _pct(ba["acceptance_rate"])),
        ("respinte dal decisore AI", mo["rejected_by_ai"], ba["rejected_by_ai"]),
        ("respinte da una persona", mo["rejected_by_operator"], ba["rejected_by_operator"]),
        ("corse finite", mo["finished"], ba["finished"]),
        ("corse finite con GO", mo["useful_go"], ba["useful_go"]),
    ]
    lines += [f"| {a} | {b} | {c} |" for a, b, c in righe]
    decisioni = sorted(set(mo["ai_decisions"]) | set(ba["ai_decisions"]))
    if decisioni:
        lines += ["", "Decisioni del decisore AI sulle proposte:", ""]
        lines += [
            f"- {d}: modello {mo['ai_decisions'].get(d, 0)}, "
            f"baseline {ba['ai_decisions'].get(d, 0)}"
            for d in decisioni
        ]
    t = m["planner_tokens"]
    lines += [
        "",
        f"Consumo del planner: {t['llm_calls']} chiamate, {t['input_tokens']} token in "
        f"ingresso e {t['output_tokens']} in uscita (solo token).",
        "",
    ]
    return "\n".join(lines)


async def run() -> int:
    cfg = lc.config().planner_report
    raw = os.getenv("LIMEN_PLANNER_REPORT_DAYS", "").strip()
    since = datetime.now(UTC) - timedelta(days=int(raw)) if raw else None
    async with lifespan_pool():
        sessions = await lab_planner_sessions_repo.since(since or _DA_SEMPRE)
        compared = await lab_planner_sessions_repo.compare(since)
        decisions = await lab_ai_decisions_repo.proposal_decisions(since)
    metrics = lc.planner_summary(sessions, compared["by_proposer"], decisions, cfg)
    metrics["outcome"] = metrics["verdict"]["outcome"]
    # `gate.outcome`: il gate che il decisore AI legge (`lab_review.declares_gate`).
    metrics["gate"] = {**metrics["verdict"], **cfg.model_dump()}
    metrics["since"] = since.isoformat() if since else None
    metrics["planner_tokens"] = tokens_only(compared["planner_spend"])
    name = f"planner_report_{datetime.now(UTC):%Y%m%d}"
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / f"{name}.metriche.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(REPORTS_DIR / f"{name}.md", report_body(metrics))
    log.info("planner_report.done", outcome=metrics["outcome"], report=str(report))
    return 0


__all__ = ["report_body", "run", "tokens_only"]
