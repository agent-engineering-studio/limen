"""``limen-lab``: il laboratorio come strumenti MCP di sola lettura (#866).

Gli stessi dati della REST: esperimenti, corse, programma, benchmark,
calibrazioni in vigore e registro delle applicazioni. Gli strumenti di lettura
non scrivono. Quelli dell'operatore (`lab_add`, `lab_pause`, ...) esistono solo
con `LAB__ADMIN_TOKEN` impostato (fail-closed), prendono `admin_token` e fanno
quello che fa `limen lab`, con ogni azione in `lab_actions` (#884).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

from limen.cli import lab_azioni
from limen.core import lab_control
from limen.lab_api import dashboard, letture

SERVER_NAME = "limen-lab"

ISTRUZIONI = """\
Il laboratorio di Limen: misure riproducibili di quanto Limen prevede frane,
alluvioni e incendi, e i parametri che ne vengono.

- `lab_benchmark` dà i benchmark champion-challenger: soglia calibrata sui soli
  giorni di calibrazione, recall con anticipo dimostrato (quella dell'obiettivo
  del 90 %) e con il giorno D (limite alto), carico sui comuni-giorno, intervalli
  bootstrap per episodio. Un valore `null` è non misurato, mai zero.
- `lab_calibrazioni` dà i numeri regolabili in vigore per pericolo e l'impronta
  del loro YAML; `lab_applicazioni` i cambi fatti dal laboratorio.
- `lab_esperimenti`, `lab_esperimento`, `lab_tentativi`, `lab_programma`: la coda,
  le corse con commit e risorse, le issue di misura.
- `lab_stato` dà la coda con avanzamento, tentativi, durate, risorse e
  impronte, la salute del laboratorio (allarmi se una corsa supera il tempo o
  smette di battere) e il planner di oggi contro i tetti giornalieri;
  `lab_storia` le corse di un'issue o di un'impronta, con le decisioni GO/NO-GO.
- `lab_objectives` dà gli obiettivi delle epiche (#345, #712, #713, #714,
  #850): per tappa soglia, valore ufficiale, migliore, distanza e stato.
- `lab_ai_decisions` dà le decisioni del decisore AI, che decide dentro i gate
  deterministici, con il perché e l'esito (`confirmed`, `reverted`, `pending`).

Sono stime di un sistema di ricerca, non allerte ufficiali: quelle sono del
Dipartimento della Protezione Civile e delle Regioni.
"""


ISTRUZIONI_SCRITTURA = """\
Con `LAB__ADMIN_TOKEN` impostato sul server il laboratorio ha anche gli strumenti
dell'operatore, ciascuno col parametro `admin_token`: `lab_add`, `lab_cancel`,
`lab_retry`, `lab_decide`, `lab_params_approve`, `lab_params_rollback`,
`lab_pause`, `lab_resume`, `lab_correct_event`. Fanno quello che fa
`limen lab ...` e ogni azione resta in `lab_actions`. Senza il token non
esistono. `lab_pause` ferma le corse nuove e il planner; quella in corso finisce.
`lab_correct_event` corregge un fatto del catalogo della verità senza toccare le
fonti, con una riga in `event_corrections`: la vedono le misure sul catalogo
(truth-catalog, benchmark, tune-alert-rule, prospective-shadow, active-health,
eo-quality-report, truth-audit, analogs, verifications-report, failure-report,
measure-radar), il backtest frane e le etichette ML (data, comune, doppione) e i
backtest alluvione e incendio (la sola data, sui poligoni EMS e dei catasti
regionali; non sui perimetri EFFIS del backtest incendio, un altro strato).
"""


async def lab_esperimenti(limite: int = 50) -> list[dict[str, Any]]:
    """Gli esperimenti del laboratorio, dal più recente, senza report."""
    return await letture.esperimenti(max(1, min(limite, 500)), 0)


async def lab_esperimento(esperimento_id: int) -> dict[str, Any] | None:
    """Un esperimento con report e metriche; ``null`` se non esiste."""
    return await letture.esperimento(esperimento_id)


async def lab_tentativi(esperimento_id: int) -> list[dict[str, Any]] | None:
    """Le corse di un esperimento: stato, commit, errori, risorse, metriche."""
    return await letture.tentativi(esperimento_id)


async def lab_programma() -> dict[str, Any]:
    """Le issue di misura e le loro corse, o perché oggi non ne hanno."""
    return letture.programma()


async def lab_benchmark(limite: int = 10) -> list[dict[str, Any]]:
    """I benchmark champion-challenger, dal più recente, con le metriche."""
    return await letture.benchmark(max(1, min(limite, 200)))


async def lab_calibrazioni() -> dict[str, Any]:
    """I numeri regolabili in vigore per pericolo, con l'impronta del loro YAML."""
    return letture.calibrazioni()


async def lab_applicazioni() -> dict[str, Any]:
    """Il registro dei parametri applicati dal laboratorio (#880)."""
    return await letture.applicazioni()


async def lab_stato() -> dict[str, Any]:
    """Coda, salute del laboratorio e planner di oggi contro i tetti (#879)."""
    return await letture.stato()


async def lab_storia(issue: int | None = None, impronta: str | None = None) -> list[dict[str, Any]]:
    """Gli esperimenti di un'issue o di un prefisso d'impronta, con tentativi e decisioni."""
    if (issue is None) == (impronta is None):
        raise ValueError("serve issue oppure impronta, uno dei due")
    if impronta is not None and not re.fullmatch(r"[0-9a-fA-F]{6,64}", impronta):
        raise ValueError("l'impronta è un prefisso esadecimale di almeno sei cifre")
    return await letture.storia(issue=issue, impronta=impronta)


async def lab_ai_decisions(limit: int = 50) -> list[dict[str, Any]]:
    """Le decisioni del decisore AI (accept/reject, GO/NO-GO, activate), dalla più recente.

    Ognuna con il perché in italiano, se il gate deterministico è passato, il
    modello (vuoto = decisa dal gate, senza modello) e l'esito: `pending`,
    `confirmed` (ha retto), `reverted` (rollback o esperimento NO-GO). Al più 200."""
    return await letture.ai_decisions(limit)


async def lab_scheduled_checks() -> dict[str, Any]:
    """I controlli programmati: cadenza, prossima scadenza, ultima corsa ed esito (GO/NO-GO)."""
    return await dashboard.scheduled_checks()


async def lab_objectives() -> dict[str, Any]:
    """Gli obiettivi delle epiche verso cui lavora il laboratorio e quanto manca.

    Per ogni obiettivo le tappe in ordine (la corrente è la prima non raggiunta),
    con il comando che dà il numero ufficiale, la soglia, l'ultimo valore, il
    migliore, la distanza (`gap`, 0 = raggiunto) e lo stato. `null` è non
    misurato, mai zero."""
    return await dashboard.objectives()


STRUMENTI = (
    lab_esperimenti,
    lab_esperimento,
    lab_tentativi,
    lab_programma,
    lab_benchmark,
    lab_calibrazioni,
    lab_applicazioni,
    lab_stato,
    lab_storia,
    lab_ai_decisions,
    lab_scheduled_checks,
    lab_objectives,
)


async def _azione(
    admin_token: str, fa: Callable[[], Awaitable[lab_control.Esito]]
) -> dict[str, Any]:
    lab_control.check_token(admin_token)
    return (await fa()).to_dict()


async def lab_add(
    admin_token: str,
    nome: str,
    comando: str = "backtest",
    aoi: str | None = None,
    pericolo: str | None = None,
    issue: int | None = None,
    parametri: list[str] | None = None,
    argomenti: list[str] | None = None,
    descrizione: str = "",
    priorita: int = 0,
    dopo: list[str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Mette una misura in coda (`limen lab add`). `parametri` sono `LIMEN_X=valore`."""
    return await _azione(
        admin_token,
        lambda: lab_azioni.aggiungi(
            nome=nome,
            comando=comando,
            aoi=aoi,
            pericolo=pericolo,
            issue=issue,
            parametri=parametri,
            argomenti=argomenti,
            descrizione=descrizione,
            priorita=priorita,
            dopo=dopo,
            force=force,
            actor=lab_azioni.MCP_ACTOR,
        ),
    )


async def lab_cancel(admin_token: str, esperimento_id: int) -> dict[str, Any]:
    """Toglie un esperimento dalla coda (`limen lab cancel`)."""
    return await _azione(
        admin_token, lambda: lab_azioni.annulla(esperimento_id, lab_azioni.MCP_ACTOR)
    )


async def lab_retry(admin_token: str, esperimento_id: int) -> dict[str, Any]:
    """Rimette in coda una corsa fallita o annullata (`limen lab retry`)."""
    return await _azione(
        admin_token, lambda: lab_azioni.riprova(esperimento_id, lab_azioni.MCP_ACTOR)
    )


async def lab_decide(
    admin_token: str, esperimento_id: int, decisione: str, nota: str = "", force: bool = False
) -> dict[str, Any]:
    """La decisione GO / NO-GO / INCONCLUSIVE su un esperimento finito (`limen lab decide`).

    INCONCLUSIVE: l'evidenza non basta per GO né per NO-GO (#978)."""
    return await _azione(
        admin_token,
        lambda: lab_azioni.decidi(
            esperimento_id, decisione, nota, force=force, actor=lab_azioni.MCP_ACTOR
        ),
    )


async def lab_params_approve(admin_token: str, version_id: int, nota: str) -> dict[str, Any]:
    """Autorizza una versione di parametri proposta (`limen lab params approve`)."""
    return await _azione(
        admin_token, lambda: lab_azioni.params_approve(version_id, nota, lab_azioni.MCP_ACTOR)
    )


async def lab_params_rollback(admin_token: str, pericolo: str, motivo: str) -> dict[str, Any]:
    """Il kill switch: toglie la versione attiva di un pericolo (`limen lab params rollback`)."""
    return await _azione(
        admin_token, lambda: lab_azioni.params_rollback(pericolo, motivo, lab_azioni.MCP_ACTOR)
    )


async def lab_pause(admin_token: str, nota: str = "") -> dict[str, Any]:
    """Ferma le corse nuove e il planner; quella in corso finisce (`limen lab pause`).
    ``nota`` è il perché, nel registro delle azioni."""
    return await _azione(admin_token, lambda: lab_azioni.pausa(lab_azioni.MCP_ACTOR, nota))


async def lab_resume(admin_token: str, nota: str = "") -> dict[str, Any]:
    """Toglie la pausa (`limen lab resume`); ``nota`` è il perché, nel registro."""
    return await _azione(admin_token, lambda: lab_azioni.riprendi(lab_azioni.MCP_ACTOR, nota))


async def lab_correct_event(
    admin_token: str,
    event_id: str,
    field: str,
    value: Any,
    reason: str,
    hazard: str | None = None,
) -> dict[str, Any]:
    """Corregge un fatto del catalogo della verità (`limen lab correct-event`).

    `event_id` è `<fonte>:<chiave>` di una segnalazione dell'evento; `field` uno di
    `occurred_at` (ISO con fuso), `istat_code` (un comune dell'evento),
    `duplicate_of` (`<fonte>:<chiave>`, o null per separarlo), `independent` (la
    fonte è o non è indipendente dalla taratura: il filtro
    `LIMEN_TRUTH_INDEPENDENT_ONLY`). `hazard` serve solo se l'id è in più pericoli.
    Vale per frane, alluvioni e incendi; un doppione può puntare a un evento di un
    altro registro dello stesso pericolo (una verifica di cronaca → ITALICA o EMS).
    Le fonti restano intatte; la vedono le misure sul catalogo e i backtest (per
    alluvione e incendio solo la data, sui poligoni EMS e dei catasti; EFFIS no)."""
    from limen.core.event_corrections import AI_PREFIX

    # Chi usa questo strumento è un modello: vale come AI (limite di spostamento
    # della data, niente attraversamento del periodo sigillato). Una persona
    # corregge dalla CLI.
    return await _azione(
        admin_token,
        lambda: lab_azioni.correct_event(
            event_id, field, value, reason, f"{AI_PREFIX}{lab_azioni.MCP_ACTOR}", hazard=hazard
        ),
    )


#: Scrivono: li registra `costruisci` solo con `LAB__ADMIN_TOKEN` impostato.
STRUMENTI_SCRITTURA: tuple[Callable[..., Awaitable[Any]], ...] = (
    lab_add,
    lab_cancel,
    lab_retry,
    lab_decide,
    lab_params_approve,
    lab_params_rollback,
    lab_pause,
    lab_resume,
    lab_correct_event,
)


def strumenti() -> list[Callable[..., Awaitable[Any]]]:
    """Quelli di lettura, e quelli di scrittura solo con il token sul server (fail-closed)."""
    scrittura = STRUMENTI_SCRITTURA if lab_control.write_tools_enabled() else ()
    return [*STRUMENTI, *scrittura]


def costruisci() -> Any:
    """Il server, sull'SDK MCP ufficiale via limen-agents, senza i dati aperti."""
    from limen_agents.mcp_server import create_server

    return create_server(
        name=SERVER_NAME,
        title="limen-lab",
        instructions=ISTRUZIONI
        + ("\n" + ISTRUZIONI_SCRITTURA if lab_control.write_tools_enabled() else ""),
        evidence_tools=False,
        extra_tools=strumenti(),
    )
