"""PreToolUse: a PR opens only when the checks its content needs have run on that content.

The hook cannot start a sub-agent: it says which ones are missing and Claude starts them. It is a
reminder for Claude, not a lock: CI has the last word. With the user's consent,
LIMEN_PR_SKIP="<reason>" in front of the command lets it through, and the reason stays in the
transcript.
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any

import receipts

_HEREDOC = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?\n[ \t]*\3(?=\W|$)", re.DOTALL)
_ASSIGN = re.compile(r"(\w+)=(.*)", re.DOTALL)
_KEYWORDS = {
    "if",
    "then",
    "else",
    "elif",
    "do",
    "while",
    "until",
    "!",
    "{",
    "time",
    "command",
    "exec",
    "env",
    "nohup",
}
_MOVES = {
    "add",
    "commit",
    "checkout",
    "switch",
    "merge",
    "rebase",
    "cherry-pick",
    "pull",
    "reset",
    "am",
}
_HOW = {
    receipts.GATE: "run the gate-runner agent with the full gate (scripts/gate.sh full), "
    "after committing",
}


class UnreadableError(ValueError):
    """The command opens a PR, but from where cannot be read from its text."""


def commands(text: str) -> list[list[str]]:
    """The simple commands of a shell line, quotes resolved and heredoc bodies left out."""
    text = _HEREDOC.sub(r"\1", text).replace("\\\n", " ")
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace, lexer.commenters, lexer.whitespace_split = " \t\r", "", True
    out: list[list[str]] = [[]]
    for token in lexer:
        if token and set(token) <= set(";&|()\n"):
            out.append([])
            continue
        out[-1].append(token)
        if "$(" in token:
            out += [*commands(token.split("$(", 1)[1]), []]
    return [c for c in out if c]


def option(args: list[str], *names: str) -> str | None:
    for i, arg in enumerate(args):
        for name in names:
            if arg == name and i + 1 < len(args):
                return args[i + 1]
            if arg.startswith(name + "="):
                return arg[len(name) + 1 :]
    return None


def opens_pr(args: list[str]) -> bool:
    if args[:1] == ["api"]:
        writes = {"-f", "-F", "--field", "--raw-field", "--input", "-X", "--method"}
        if (option(args, "-X", "--method") or "POST").upper() != "POST":
            return False
        path = next((a for a in args[1:] if a.split("?")[0].endswith("/pulls")), None)
        return path is not None and bool(writes & {a.split("=")[0] for a in args})
    words = [
        a for i, a in enumerate(args) if a not in ("-R", "--repo") and args[i - 1 : i] != ["-R"]
    ]
    words = [a for a in words if not a.startswith("--repo=") and a != option(args, "--repo")]
    return words[:1] == ["pr"] and words[1:2] in (["create"], ["new"])


def proposal(event: dict[str, Any]) -> tuple[Path, str, str | None] | None:
    """Folder, ref and repository of the PR about to be opened, or None when there is none."""
    folder, data = Path(event["cwd"]), event["tool_input"]
    if event["tool_name"] != "Bash":
        where = "{}/{}".format(data.get("owner"), data.get("repo")) if data.get("repo") else None
        return folder, str(data.get("head") or "HEAD").split(":")[-1], where
    try:
        lines = commands(data["command"])
    except ValueError:  # unbalanced quotes: shlex cannot read it, the shell perhaps can
        if re.search(r"\bgh\s+pr\s+(create|new)\b", data["command"]):
            return folder, "HEAD", None
        return None
    moved = False
    for words in lines:
        skip = False
        if words[:1] == ["timeout"]:
            words = words[2:]
        while words and (words[0] in _KEYWORDS or _ASSIGN.fullmatch(words[0])):
            found = _ASSIGN.fullmatch(words[0])
            skip = skip or bool(found and found.group(1) == "LIMEN_PR_SKIP" and found.group(2))
            words = words[1:]
        if len(words) > 1 and words[0] == "cd":
            folder = folder / Path(words[1]).expanduser()
        moved = moved or (words[:1] == ["git"] and bool(_MOVES & set(words[1:4])))
        if not words or Path(words[0]).name != "gh" or not opens_pr(words[1:]):
            continue
        if skip:
            return None
        if moved:
            raise UnreadableError(
                "the same command changes the branch first; do that, run the checks, and open "
                "the PR in a command of its own"
            )
        head = option(words, "--head", "-H") or "HEAD"
        if "$" in head or "$" in str(folder):
            raise UnreadableError("write the branch and the folder literally, not as variables")
        return folder, head.split(":")[-1], option(words, "--repo", "-R")
    return None


def elsewhere(root: Path, where: str | None) -> bool:
    """The PR goes to another repository, which has rules of its own."""
    if not where:
        return False
    origin = re.sub(r"\.git$", "", receipts.git(root, "remote", "get-url", "origin"))
    return not origin.lower().endswith(where.lower().split("github.com/")[-1])


def main() -> int:
    event = json.load(sys.stdin)
    try:
        target = proposal(event)
        if target is None:
            return 0
        root = receipts.toplevel(target[0])
        if elsewhere(root, target[2]):
            return 0
        level, left = receipts.missing(root, target[1])
    except Exception as exc:  # a guard that breaks must say so, not wave the PR through
        detail = getattr(exc, "stderr", None) or exc
        sys.stderr.write(
            f"PR guard could not read the branch: {detail}\nCheck the folder and the branch name, "
            "then retry. If the guard itself is wrong, tell the user: only they can allow "
            'LIMEN_PR_SKIP="<reason>".\n'
        )
        return 2
    if not left:
        return 0
    steps = "\n".join(f"- {n}: {_HOW.get(n, 'run this agent on the whole branch')}" for n in left)
    sys.stderr.write(
        f"PR not opened: tier {level}, still missing on this content:\n{steps}\n"
        "Start them now with the branch checked out here, reviewers in parallel, then check each "
        "finding against the code, fix, and open the PR.\n"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
