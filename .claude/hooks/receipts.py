"""Receipts: which checks finished, and on exactly which content.

A receipt is keyed by the git tree of the tracked files, not by the commit: rewording a message
keeps it, changing a file does not. They live in the common git directory, so every worktree sees
them and none is ever committed. Standard library only, Python 3.9: hooks run on the system Python.

    receipts.py write gate     after a green full gate (scripts/gate.sh does it)
    receipts.py status         what the branch needs and what it has
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

GATE = "gate"
#: A fix made after a review does not ask for a new review while it stays this small and touches
#: only files the reviewer saw. Tests and texts are free; the gate has no such margin.
REVIEW_MARGIN_LINES = 60

MIGRATIONS = "src/limen/data/migrations/"
_SCORING = re.compile(r"^src/limen/(config/hazards/|core/scoring/|core/cascades/|core/features/)")
_TOP = re.compile(
    r"^src/limen/(config/|core/scoring/|core/cascades/|core/features/|data/migrations/"
    r"|notifications/|core/(active_rule|comune_alerts|levels|parameter_promotion)\.py"
    r"|agents/executors/(alert_dispatch|persist_result|risk_scoring|escalation_gate)\.py)"
)
_INERT = re.compile(r"\.(md|png|jpe?g|svg|webp|gif)$")
_CODE = re.compile(r"^(src/limen/|frontend/src/|satellite/src/)")
_TEST = re.compile(r"(^|/)(tests|__tests__)/")


def git(root: Path | str, *args: str, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True, env=env
    )
    return done.stdout.strip()


def toplevel(path: Path | str) -> Path:
    return Path(git(path, "rev-parse", "--show-toplevel"))


def store(root: Path | str) -> Path:
    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    return common / "limen-receipts"


def worktree_tree(root: Path) -> str:
    """The tree of the tracked files as they are on disk, without touching the real index."""
    index = Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "index"
        copy.write_bytes(index.read_bytes())
        env = {**os.environ, "GIT_INDEX_FILE": str(copy)}
        git(root, "add", "-u", ".", env=env)
        return git(root, "write-tree", env=env)


def write(root: Path, name: str, tree: str) -> None:
    folder = store(root) / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / tree).touch()


def has(root: Path, name: str, tree: str) -> bool:
    return (store(root) / name / tree).exists()


def base_of(root: Path, ref: str) -> str:
    for main in ("origin/main", "main"):
        try:
            return git(root, "merge-base", ref, main)
        except subprocess.CalledProcessError:
            continue
    raise RuntimeError("no main branch to compare with")


def changed(root: Path, old: str, new: str) -> dict[str, int]:
    """Path -> changed lines. Renames count as delete plus add; a binary file counts as 1."""
    out: dict[str, int] = {}
    for row in git(root, "diff", "--no-renames", "--numstat", old, new).splitlines():
        added, removed, path = row.split("\t", 2)
        out[path] = 1 if added == "-" else int(added) + int(removed)
    return out


def inert(path: str) -> bool:
    """Text and images nobody executes. Claude's own instructions are not among them."""
    return bool(_INERT.search(path)) and path != "CLAUDE.md" and not path.startswith(".claude/")


def tier(paths: list[str]) -> str:
    if all(inert(p) for p in paths):
        return "light"
    return "top" if any(_TOP.match(p) for p in paths) else "normal"


def reviewers(paths: list[str]) -> list[str]:
    if tier(paths) == "light":
        return []
    out = ["invariant-reviewer", "bug-reviewer"]
    if any(p.startswith(MIGRATIONS) for p in paths):
        out.append("migration-reviewer")
    if any(_SCORING.match(p) for p in paths):
        out.append("scoring-analyst")
    return out


def reviewed(root: Path, name: str, base: str, tree: str) -> bool:
    if has(root, name, tree):
        return True
    folder = store(root) / name
    if not folder.is_dir():
        return False
    proposed = changed(root, base, tree)
    recent = sorted(folder.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:20]
    for receipt in recent:
        try:
            seen = changed(root, base, receipt.name)
            since = changed(root, receipt.name, tree)
        except subprocess.CalledProcessError:
            continue  # tree already collected by git gc
        # What main brought in with a merge is not this branch's work.
        mine = {
            p: n for p, n in since.items() if p in proposed and not inert(p) and not _TEST.search(p)
        }
        if set(mine) <= set(seen) and sum(mine.values()) <= REVIEW_MARGIN_LINES:
            return True
    return False


def missing(root: Path, ref: str) -> tuple[str, list[str]]:
    """The tier of what ``ref`` proposes, and what still has to run on it."""
    base = base_of(root, ref)
    tree = git(root, "rev-parse", ref + "^{tree}")
    paths = list(changed(root, base, tree))
    out = [] if has(root, GATE, tree) else [GATE]
    out += [name for name in reviewers(paths) if not reviewed(root, name, base, tree)]
    return tier(paths), out


def untested_code(paths: list[str]) -> bool:
    return any(_CODE.match(p) and not _TEST.search(p) for p in paths) and not any(
        _TEST.search(p) for p in paths
    )


def main(argv: list[str]) -> int:
    root = toplevel(".")
    if argv == ["write", GATE]:
        write(root, GATE, worktree_tree(root))
        return 0
    if argv == ["status"]:
        level, left = missing(root, "HEAD")
        sys.stdout.write("tier: {}\nmissing: {}\n".format(level, ", ".join(left) or "nothing"))
        return 0
    sys.stderr.write(__doc__ or "")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
