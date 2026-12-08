"""`make up-stack` e `make deploy` tolgono il vecchio `limen-worker` (#884).

Il servizio `worker` è diventato `core`: senza `--remove-orphans` il container
vecchio resta, con il suo scheduler, accanto a quello nuovo.
"""

from __future__ import annotations

import re
from pathlib import Path

MAKEFILE = (Path(__file__).resolve().parents[2] / "Makefile").read_text(encoding="utf-8")


def _ricetta(bersaglio: str) -> str:
    m = re.search(rf"^{bersaglio}:.*?(?=^\S)", MAKEFILE, re.S | re.M)
    assert m, bersaglio
    return m.group(0)


def test_up_stack_toglie_gli_orfani() -> None:
    assert "up -d --remove-orphans" in _ricetta("up-stack")


def test_deploy_toglie_gli_orfani() -> None:
    assert "--remove-orphans" in _ricetta("deploy")
