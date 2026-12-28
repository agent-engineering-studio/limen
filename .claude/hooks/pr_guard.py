"""PreToolUse: a PR opens only when the checks its content needs have run on that content.

The hook cannot start a sub-agent: it says which ones are missing and Claude starts them.
With the user's consent, LIMEN_PR_SKIP="<reason>" in front of the command lets it through; the
reason stays visible in the transcript.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import receipts

_CREATE = re.compile(r"(?:^|[;&|(\n])\s*((?:\w+=(?:\"[^\"]*\"|'[^']*'|\S*)\s+)*)gh\s+pr\s+create\b")
_HEAD = re.compile(r"\s(?:--head|-H)[ =]([\w./:-]+)")
_CD = re.compile(r"(?:^|[;&|(\n])\s*cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)")
_HOW = {
    receipts.GATE: "run the gate-runner agent with the full gate (scripts/gate.sh full), "
    "after committing",
}


def proposal(event: dict[str, Any]) -> tuple[Path, str] | None:
    """The folder and the ref a PR would be opened from, or None when this opens no PR."""
    folder, data = Path(event["cwd"]), event["tool_input"]
    if event["tool_name"] != "Bash":
        return folder, str(data.get("head") or "HEAD").split(":")[-1]
    command = data["command"]
    create = _CREATE.search(command)
    if not create or re.search(r"\bLIMEN_PR_SKIP=(\"[^\"]+\"|'[^']+'|[^\s\"']+)", create.group(1)):
        return None
    for step in _CD.finditer(command[: create.start() + 1]):
        folder = folder / Path(step.group(1).strip("\"'")).expanduser()
    head = _HEAD.search(command[create.end() :])
    return folder, head.group(1).split(":")[-1] if head else "HEAD"


def main() -> int:
    event = json.load(sys.stdin)
    target = proposal(event)
    if target is None:
        return 0
    try:
        root = receipts.toplevel(target[0])
        level, left = receipts.missing(root, target[1])
    except Exception as exc:  # a guard that breaks must say so, not wave the PR through
        sys.stderr.write(f"PR guard could not read the branch: {exc}\n")
        return 2
    if not left:
        return 0
    steps = "\n".join(f"- {n}: {_HOW.get(n, 'run this agent on the branch')}" for n in left)
    sys.stderr.write(
        f"PR not opened: tier {level}, still missing on this exact content:\n{steps}\n"
        "Start them now, reviewers in parallel, then check each finding against the code, fix, "
        "and open the PR.\n"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
