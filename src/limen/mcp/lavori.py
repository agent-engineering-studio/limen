"""I lavori lunghi che ``limen-ops`` avvia: portare i dati in pari, fotografarli.

Passano tutti da ``scripts/refresh.sh``, che ha già il controllo del disco, il
lucchetto contro due corse insieme, i tetti di tempo e l'indirizzo dell'istanza
meteo visto dall'host. Nel container lo script non c'è: lì si rifiuta.
"""

from __future__ import annotations

import asyncio
import re
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from limen.core.logging import get_logger

log = get_logger(__name__)

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "refresh.sh"
#: Il modo di ``refresh.sh`` per ogni lavoro. Nessuno dei due pubblica.
MODI = {"cycle": "--dati", "export": "--prova"}


@dataclass(slots=True)
class _Lavoro:
    processo: asyncio.subprocess.Process
    uscita: Path
    avviato: datetime


#: Lo stato si legge senza token: niente percorsi della macchina.
_PERCORSO = re.compile(r"(?<!\w)/\S+")

_lavori: dict[str, _Lavoro] = {}


async def avvia(nome: str) -> dict[str, Any]:
    """Avvia e torna subito; l'esito si legge con :func:`stato`."""
    if not SCRIPT.is_file():
        return {"error": "disponibile solo dove c'è il repository di Limen, non nel container"}
    if any(v.processo.returncode is None for v in _lavori.values()):
        return {"error": "un altro lavoro è in corso: leggi tool_cycle_status"}
    with tempfile.NamedTemporaryFile(prefix=f"limen-{nome}-", suffix=".log", delete=False) as f:
        uscita = Path(f.name)
        processo = await asyncio.create_subprocess_exec(
            "bash",
            str(SCRIPT),
            MODI[nome],
            stdin=asyncio.subprocess.DEVNULL,
            stdout=f,
            stderr=asyncio.subprocess.STDOUT,
            cwd=SCRIPT.parents[1],
            # Il client può chiudere il server MCP a metà: il lavoro finisce lo stesso.
            start_new_session=True,
        )
    _lavori[nome] = _Lavoro(processo, uscita, datetime.now(UTC))
    log.info("mcp.lavoro.avviato", nome=nome, pid=processo.pid)
    return {"avviato": nome, "alle": _lavori[nome].avviato.isoformat()}


def stato() -> dict[str, Any]:
    """I lavori avviati da questo server: in corso o finiti, con le ultime righe."""
    out: dict[str, Any] = {}
    for nome, lavoro in _lavori.items():
        codice = lavoro.processo.returncode
        try:
            righe = lavoro.uscita.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            righe = []
        out[nome] = {
            "avviato": lavoro.avviato.isoformat(),
            "in_corso": codice is None,
            "riuscito": None if codice is None else codice == 0,
            "ultime_righe": [_PERCORSO.sub("…", r) for r in righe if r.startswith("[refresh]")][
                -5:
            ],
        }
    return out
