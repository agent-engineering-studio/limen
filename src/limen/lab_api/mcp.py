"""``limen-lab``: il laboratorio come strumenti MCP di sola lettura (#866).

Gli stessi dati della REST: esperimenti, corse, programma, benchmark,
calibrazioni in vigore e registro delle applicazioni. Nessuno strumento scrive.
"""

from __future__ import annotations

import re
from typing import Any

from limen.lab_api import letture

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

Sono stime di un sistema di ricerca, non allerte ufficiali: quelle sono del
Dipartimento della Protezione Civile e delle Regioni.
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
)


def costruisci() -> Any:
    """Il server, sull'SDK MCP ufficiale via limen-agents, senza i dati aperti."""
    from limen_agents.mcp_server import create_server

    return create_server(
        name=SERVER_NAME,
        title="limen-lab",
        instructions=ISTRUZIONI,
        evidence_tools=False,
        extra_tools=list(STRUMENTI),
    )
