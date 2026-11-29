"""Deterministic fidelity checks for LLM briefings (B3 eval).

The briefing prompt states binding rules ("Verrà controllata in
post-processing"): length 150-250 words, no invented numbers, no bullet lists,
no alarm terms, no imperatives. The check is :mod:`limen_agents.checks` —
pure functions, no LLM, no I/O — usable both as an offline eval over stored
briefings and as a runtime guard. This module keeps Limen's import path.
"""

from __future__ import annotations

from limen_agents.checks import (
    BriefingEval,
    allowed_numbers_from_payload,
    allowed_numbers_from_text,
    evaluate_briefing,
    unknown_numbers,
)

__all__ = [
    "BriefingEval",
    "allowed_numbers_from_payload",
    "allowed_numbers_from_text",
    "evaluate_briefing",
    "unknown_numbers",
]
