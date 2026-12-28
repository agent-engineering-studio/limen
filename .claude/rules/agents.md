---
paths:
  - ".claude/agents/**"
  - ".claude/skills/**"
  - ".claude/hooks/**"
---

# Sub-agents: models, tools and rules

The full table behind the «Sub-agents» section of `CLAUDE.md`.

**The model follows the kind of work, not the importance of the task:**

| Sub-agent | Model | Why that model | Tools | Use it when |
|-----------|-------|----------------|-------|-------------|
| `code-searcher` | `haiku`, effort low | Mechanical: grep and list `file:riga`, no judgement | Read, Grep, Glob — no CLAUDE.md | Before renaming or changing a signature; any "where is X used" |
| `gate-runner` | `haiku`, effort low | Runs commands and compresses output; never decides a fix | Bash, Read, Grep, Glob — no CLAUDE.md | After every change, before a commit (ruff, mypy, pytest unit, SPA) |
| `mechanic` | `haiku`, effort low | Applies text already decided, no judgement | Read, Grep, Glob, Edit, Write, Bash — no CLAUDE.md | Renames over a given list, IT/EN strings given verbatim, links, fixtures |
| `bug-investigator` | `opus`, effort high | Causal reasoning across files; a wrong cause wastes every later step | read-only + single tests | First step of `limen-bugfix` |
| `test-writer` | `sonnet`, effort medium | A test against a known cause and a given expected value | Read, Grep, Glob, Bash, Edit, Write — tests only | After the cause, before the fix; never the fixer |
| `py-implementer` | `sonnet`, effort medium | Writes code against a fixed contract and a given test | Read, Grep, Glob, Bash, Edit, Write | One Python/SQL task of an approved plan |
| `spa-implementer` | `sonnet`, effort medium | Same, for the SPA | Read, Grep, Glob, Bash, Edit, Write | One `frontend/` task of an approved plan |
| `bug-reviewer` | `sonnet`, effort high | Run-time bugs, on a different model from `invariant-reviewer`: different blind spots | read-only + git | Before every PR that changes code, in parallel with `invariant-reviewer` |
| `migration-reviewer` | `sonnet`, effort high | Checklist review with SQL reasoning, narrow scope | read-only + git | Every new `NNN_*.sql` |
| `db-inspector` | `sonnet`, effort medium | Writes correct SQL against a known schema; read-only transaction | Bash (psql via `docker exec`), read-only | When a number from the DB beats a guess. **Operational DB: needs user approval** |
| `source-prober` | `sonnet`, effort medium | Reads the client, reproduces the call, compares formats | Bash (curl), WebFetch, read-only | An integration returns empty/zero — before blaming credentials or quota |
| `spec-reviewer` | `sonnet`, effort high | Checklist review, one requirement at a time, with evidence | read-only + git | Before the PR of a change that has a spec, through `limen-converge` |
| `invariant-reviewer` | `opus`, effort high | Cross-file judgement against the whole invariants table and `.claude/rules/`; a miss here ships a reassuring zero | read-only + git | Before every non-trivial commit/PR |
| `scoring-analyst` | `opus`, effort high | Causal reasoning across YAML → bundle → engine → breakdown, and the cost of moving the V1 champion | read-only | A score looks wrong, an event was missed, or before touching `config/hazards/*.yaml` |

Rules for adding or changing one:

- `haiku` only for work with no judgement (search, run, summarise output,
  apply given text); `sonnet` for bounded analysis with a checklist or code
  against a fixed contract; `opus` only where a wrong
  verdict costs a release (invariants, scoring). Never `opus` for search or runs.
- Mechanical agents set `omitClaudeMd: true`: a grep does not need this
  file. Reviewers and analysts keep it — it is their metro.
- Reviewers and analysts are read-only (`disallowedTools: Edit, Write,
  NotebookEdit`): they report, the main conversation fixes.
- Descriptions are short and say *when* («Usalo in modo proattivo …»); the
  detail goes in the body. Lessons already paid for (quotas, MapServer quirks,
  `node:22` not alpine) belong in the body of the agent that needs them.
- `.gitignore` keeps `.claude/*` local except `skills/`, `agents/`,
  `rules/`, `hooks/` and `settings.json`.
