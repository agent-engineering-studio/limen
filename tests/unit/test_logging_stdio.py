"""Con il trasporto stdio di `limen mcp-serve` stdout è il protocollo MCP."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

AVVIO = """
import asyncio, sys
from limen.cli import main as cli
from limen.core.logging import get_logger

async def finto() -> int:
    get_logger("prova").info("riga.di.log")
    import logging
    logging.getLogger("altra").warning("riga.stdlib")
    return 0

cli._run_mcp_serve = finto
sys.argv = ["limen", "mcp-serve"]
raise SystemExit(cli.main())
"""


def _avvia(trasporto: str | None) -> subprocess.CompletedProcess[str]:
    ambiente = {k: v for k, v in os.environ.items() if k != "LIMEN_MCP_TRANSPORT"}
    if trasporto is not None:
        ambiente["LIMEN_MCP_TRANSPORT"] = trasporto
    return subprocess.run(
        [sys.executable, "-c", AVVIO], env=ambiente, capture_output=True, text=True, check=True
    )


@pytest.mark.parametrize("trasporto", [None, "", "stdio"])
def test_con_stdio_i_log_vanno_su_stderr(trasporto: str | None) -> None:
    esito = _avvia(trasporto)
    assert esito.stdout == ""
    assert "riga.di.log" in esito.stderr
    assert "riga.stdlib" in esito.stderr


def test_con_http_i_log_restano_su_stdout() -> None:
    assert "riga.di.log" in _avvia("http").stdout
