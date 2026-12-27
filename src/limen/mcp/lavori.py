"""I lavori lunghi che ``limen-ops`` avvia: portare i dati in pari, fotografarli.

Passano tutti da ``scripts/refresh.sh``, che ha già il controllo del disco, il
lucchetto contro due corse insieme e i tetti di tempo. Sull'host è quello del
repository; nel container ``mcp`` è la copia dell'immagine, in modo ridotto
(``LIMEN_NEL_CONTAINER=1``: niente backup né pubblicazione).
"""

from __future__ import annotations

import asyncio
import re
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from limen.core.logging import get_logger

log = get_logger(__name__)

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "refresh.sh"
#: Nell'immagine il pacchetto sta nel virtualenv, e lo script non gli è accanto.
SCRIPT_IMMAGINE = Path("/app/scripts/refresh.sh")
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
#: Vero fra il controllo e la nascita del processo: due chiamate insieme non passano.
_in_avvio = False


async def avvia(nome: str) -> dict[str, Any]:
    """Avvia e torna subito; l'esito si legge con :func:`stato`."""
    script = SCRIPT if SCRIPT.is_file() else SCRIPT_IMMAGINE
    if not script.is_file():
        return {"error": "manca refresh.sh: serve il repository di Limen o il container mcp"}
    return await _lancia(nome, ["bash", str(script), MODI[nome]], script.parents[1])


async def avvia_limen(nome: str, argomenti: Sequence[str]) -> dict[str, Any]:
    """Un comando ``limen`` in sottofondo; gli argomenti li ha già controllati chi chiama."""
    return await _lancia(nome, [sys.executable, "-m", "limen.cli.main", *argomenti], None)


async def _lancia(nome: str, comando: Sequence[str], cartella: Path | None) -> dict[str, Any]:
    global _in_avvio
    if _in_avvio or any(v.processo.returncode is None for v in _lavori.values()):
        return {"error": "un altro lavoro è in corso: leggi tool_cycle_status"}
    _in_avvio = True
    try:
        with tempfile.NamedTemporaryFile(prefix=f"limen-{nome}-", suffix=".log", delete=False) as f:
            uscita = Path(f.name)
            processo = await asyncio.create_subprocess_exec(
                *comando,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=f,
                stderr=asyncio.subprocess.STDOUT,
                cwd=cartella,
                # Il client può chiudere il server MCP a metà: il lavoro finisce lo stesso.
                start_new_session=True,
            )
        _lavori[nome] = _Lavoro(processo, uscita, datetime.now(UTC))
    finally:
        _in_avvio = False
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
            "ultime_righe": [
                _PERCORSO.sub("…", r)
                for r in righe
                if r.startswith("[refresh]") or "satellite_images." in r
            ][-5:],
        }
    return out
