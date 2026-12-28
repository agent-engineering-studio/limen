"""PostToolUse on Bash: a fix commit that changes code with no test gets a question, not a block."""

from __future__ import annotations

import json
import re
import sys
import time

import receipts

_FIX = re.compile(r"^(fix|bug|corre(gg|tt|zion)|risol)", re.IGNORECASE)


def main() -> int:
    event = json.load(sys.stdin)
    if not re.search(r"\bgit\b[^;&|\n]*\bcommit\b", event["tool_input"]["command"]):
        return 0
    root = receipts.toplevel(event["cwd"])
    when, subject = receipts.git(root, "log", "-1", "--format=%ct%x09%s").split("\t", 1)
    if time.time() - int(when) > 120 or not _FIX.match(subject):
        return 0
    paths = receipts.git(root, "show", "--format=", "--name-only", "HEAD").splitlines()
    if receipts.untested_code(paths):
        sys.stderr.write(
            f"«{subject}» fixes code and adds no test. Add the test that fails without it "
            "(skill limen-bugfix), or tell the user why none is possible.\n"
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
