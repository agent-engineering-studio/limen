"""PostToolUse on Edit and Write: format the Python file and show what ruff finds.

F401 waits for the gate: an import often comes one edit before the code that uses it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import receipts


def main() -> int:
    path = Path(json.load(sys.stdin)["tool_input"]["file_path"]).resolve()
    if path.suffix != ".py" or not path.is_file():
        return 0
    try:
        root = receipts.toplevel(path.parent).resolve()
    except subprocess.CalledProcessError:
        return 0  # a scratch file outside git
    if not (root / "src/limen").is_dir():
        return 0  # another project, with a style of its own
    ruff = root / ".venv/bin/ruff"
    relative = path.relative_to(root).as_posix()
    if ".venv/" in relative or "node_modules/" in relative:
        return 0
    if not ruff.exists():
        sys.stderr.write(f"{relative} not checked: no .venv here. Run `uv sync --all-groups`.\n")
        return 2
    subprocess.run(
        [str(ruff), "format", "-q", relative], cwd=root, capture_output=True, check=False
    )
    found = subprocess.run(
        [str(ruff), "check", "-q", "--output-format", "concise", "--ignore", "F401", relative],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if found.returncode == 0:
        return 0
    sys.stderr.write("ruff:\n" + (found.stdout or found.stderr)[:3000])
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
