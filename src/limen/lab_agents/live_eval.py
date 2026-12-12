"""La verifica settimanale degli agenti su un modello vero (limen-agents#24).

Un pilota delle quattro suite di sviluppo di limen-agents (estrazione degli
eventi, revisore scientifico, fallimenti, bozze di conoscenza) gira sul
modello di `lab-agents` accanto alle sue regole deterministiche, sugli stessi
casi. Il verdetto per cancello (G2, G3, e G4 dove c'è un motore locale da
sondare: GO, NO-GO o inconcludente) e le metriche finiscono in `job_runs`, da
dove `#/lab` li mostra. Misura e basta: nessuna capacità si accende da qui.

**Il modello.** Il ruolo `LiveEval` (`LLM__MODELS__LIVE_EVAL`) dalla fabbrica
di `lab-agents`, come ogni altro job: in produzione è Claude (Haiku, a
listino). Il client della fabbrica controlla il tetto mensile prima di ogni
chiamata e scrive una riga di `spesa_llm` dopo. Tetto già raggiunto: la corsa
non parte («non misurato», nessun verdetto); raggiunto a metà: la libreria
ferma la verifica e ogni verdetto resta ``None``.

**Un motore locale** (llama.cpp, Ollama) con un modello senza prezzo si sonda
prima (JSON, tool calling, chi ha risposto: G4). Se la sonda non raggiunge il
gateway nessuna suite gira e ogni cancello è inconcludente, mai NO-GO.
"""

from __future__ import annotations

from typing import Any

from limen_agents.evals.live import run_live
from limen_agents.llm import probe

from limen.agents.llm_factory import budget
from limen.agents.llm_factory.llamacpp_factory import _post, a_pagamento
from limen.api.jobs._tracking import tracked
from limen.api.jobs.ids import JOB_LIVE_EVAL
from limen.core.logging import get_logger
from limen.lab_agents.dependencies import LabAgentsDependencies

log = get_logger(__name__)

#: Il ruolo con cui il job chiede il client: è l'origine delle righe in `spesa_llm`.
ROLE = "LiveEval"

_NON_MISURATO = "tetto mensile del modello raggiunto: non misurato"


async def run_live_eval(deps: LabAgentsDependencies) -> dict[str, Any]:
    """Una verifica: sonda se locale, pilota delle suite, cancelli; una riga di `job_runs`."""
    async with tracked(JOB_LIVE_EVAL) as metrics:
        out = await _measure(deps)
        metrics.update(out)
    return out


async def _measure(deps: LabAgentsDependencies) -> dict[str, Any]:
    from limen.core import lab_control

    if await lab_control.is_paused():
        log.info("lab.live_eval.in_pausa")
        return {"status": "skipped", "reason": "laboratorio in pausa"}
    llm = deps.settings.llm
    factory = deps.llm_factory
    client = factory.create(ROLE)
    model = client.model
    paid = a_pagamento(model)
    if paid:
        try:
            await budget.verifica(model)
        except budget.BudgetSuperatoError:
            return {"status": "skipped", "reason": _NON_MISURATO, "verdict": None}
    capabilities = None
    if not paid and factory.provider in ("llamacpp", "ollama"):
        base_url, key = (
            (llm.llamacpp_base_url, llm.llamacpp_api_key)
            if factory.provider == "llamacpp"
            else (llm.ollama_base_url, llm.ollama_api_key)
        )
        capabilities = await probe(
            base_url,
            model,
            api_key=key.get_secret_value() if key else None,
            timeout_s=llm.llamacpp_timeout_seconds,
            post=_post,
        )
        if capabilities.prompt_tokens or capabilities.completion_tokens:
            await budget.registra(
                origine=JOB_LIVE_EVAL,
                modello=capabilities.effective_model or model,
                input_tokens=capabilities.prompt_tokens,
                output_tokens=capabilities.completion_tokens,
            )
    report = await run_live(
        client,
        capabilities=capabilities,
        # Su un motore locale una risposta a pagamento è egress verso il cloud;
        # su Claude scelto apposta non c'è niente da misurare (niente G4).
        is_paid=None if paid else a_pagamento,
        cases_per_suite=deps.settings.lab.live_eval_cases_per_suite,
    )
    log.info(
        "lab.live_eval.done",
        model=model,
        verdict=report.verdict,
        budget_exceeded=report.budget_exceeded,
        gates={g.gate: g.verdict for g in report.gates},
    )
    return report.to_dict()


__all__ = ["ROLE", "run_live_eval"]
