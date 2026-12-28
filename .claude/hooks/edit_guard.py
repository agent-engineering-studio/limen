"""PreToolUse on Edit and Write: a migration already on main is never edited.

Its checksum is stored in every database that applied it, comments included.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import receipts


def on_main(root: Path, relative: str) -> bool:
    for main in ("origin/main", "main"):
        try:
            receipts.git(root, "cat-file", "-e", f"{main}:{relative}")
            return True
        except subprocess.CalledProcessError:
            continue
    return False


def main() -> int:
    path = Path(json.load(sys.stdin)["tool_input"]["file_path"]).resolve()
    if path.suffix != ".sql" or not path.parent.is_dir():
        return 0
    root = receipts.toplevel(path.parent)
    relative = path.relative_to(root.resolve()).as_posix()
    if relative.startswith(receipts.MIGRATIONS) and on_main(root, relative):
        sys.stderr.write(
            f"{relative} is already on main: its checksum is recorded in the databases, so even a "
            "comment breaks them. Add a new NNN_*.sql instead.\n"
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
