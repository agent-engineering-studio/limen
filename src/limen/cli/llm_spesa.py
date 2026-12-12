"""``limen llm-spend`` — quanto ha speso Limen su Claude e su OpenAI questo mese.

La spesa in dollari sta qui e nei log, non sul sito: la pagina pubblica
mostra solo i token (`GET /api/status/llm`).
"""

from __future__ import annotations

from limen.config.settings import get_settings
from limen.data.db import lifespan_pool
from limen.data.repos import spesa_llm_repo


async def run() -> int:
    llm = get_settings().llm
    tetti = (
        ("Claude", "anthropic", llm.anthropic_budget_mensile_usd),
        ("OpenAI", "openai", llm.openai_budget_mensile_usd),
    )
    # Solo lettura, niente migrazioni: gira anche in lab-agents, il cui ruolo non migra.
    async with lifespan_pool():
        spesa = await spesa_llm_repo.spesa_per_fornitore(llm.openai_prezzi_usd_mtok)
        per_origine = await spesa_llm_repo.consumi_del_mese("origine")
        per_modello = await spesa_llm_repo.consumi_del_mese("modello")
    for nome, fornitore, budget in tetti:
        stato = "IN PAUSA" if spesa[fornitore] >= budget else "attivo"
        print(f"spesa del mese su {nome}: {spesa[fornitore]:.4f} $ su {budget} $ ({stato})")
    for titolo, righe in (("per origine", per_origine), ("per modello", per_modello)):
        print(f"\n{titolo}:")
        for r in righe:
            print(
                f"  {r.chiave:28} {r.richieste:6} rich.  {r.input_tokens:>10} in  "
                f"{r.output_tokens:>10} out  {r.costo_usd:>10.4f} $"
            )
    return 0
