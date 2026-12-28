"""SubagentStart and SubagentStop: remember which content each reviewer read.

The tree is taken at the start, so edits made while the reviewer reads are not counted as seen.
"""

from __future__ import annotations

import json
import re
import sys

import receipts


def main() -> int:
    event = json.load(sys.stdin)
    name, agent = event["agent_type"], event["agent_id"]
    if not re.fullmatch(r"[\w-]+", name) or not re.fullmatch(r"[\w-]+", agent):
        return 0
    root = receipts.toplevel(event["cwd"])
    started = receipts.store(root) / "started"
    if event["hook_event_name"] == "SubagentStart":
        started.mkdir(parents=True, exist_ok=True)
        (started / agent).write_text(receipts.worktree_tree(root))
        return 0
    if (started / agent).exists():
        receipts.write(root, name, (started / agent).read_text())
        (started / agent).unlink()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
