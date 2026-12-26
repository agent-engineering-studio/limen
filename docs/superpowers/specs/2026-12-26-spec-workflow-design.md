# Spec workflow: requirements traced from issue to code

Date: 2026-12-26. Status: draft, awaiting approval.

## Intent

Limen has a strong rulebook (76 invariants, `.claude/rules/`, `invariant-reviewer`) and a
working delivery flow (superpowers plans, tech lead, implementers). Two links are missing:

- **What a change must do is rarely written down.** `docs/superpowers/` holds 12 plans and 3 specs.
- **Nothing checks the code against it.** `invariant-reviewer` checks rules, not requirements.

[github/spec-kit](https://github.com/github/spec-kit) (MIT, read at 1.5.2.dev0, `571736d`) covers
both with numbered requirements and its `analyze` and `converge` commands. We adopt those ideas
in our own skills. We also fix the instruction files the agents start from: `CLAUDE.md` is
60 KB, and `AGENTS.md` is an outdated copy of it.

## Goals

- **G1.** Every new feature has a spec with numbered, testable requirements.
- **G2.** Every plan task names the requirements it covers.
- **G3.** Before a PR, each requirement has a verdict backed by `file:line`.
- **G4.** `CLAUDE.md` gets shorter without losing or changing a rule.
- **G5.** Codex and Claude Code read the same rules from one place.

## Non-goals

- Installing the `specify` CLI, `.specify/` or the `speckit-*` skills.
- Rewriting existing specs and plans, or translating existing agents, skills and rules.
- Changing any invariant, threshold, application code or CI gate.
- Aligning the untracked Codex copies in `.agents/skills/` and `.codex/`. They have also
  drifted; that is a separate job.

## Approaches

| Approach | Trade-off | Outcome |
|---|---|---|
| **A. spec-kit's ideas inside the current flow** | One process; we follow upstream changes by hand | **Chosen by the user, 2026-12-26** |
| B. Full spec-kit install | Standard, upgradable commands, but two competing flows and a constitution duplicating the invariants | Rejected |
| C. Trial of the `lean` preset on one issue | Cheap, but `lean` does not rework `analyze` and `converge` | Rejected |

## Language

Decided by the user: names, prompts, templates and other new files are in English. This covers
skill and agent bodies, `lab.md`, the new `CLAUDE.md` section, and the specs and plans the skills
produce. Conversation with the user stays in Italian.

## PR 1: instruction files

1. **New `.claude/rules/lab.md`.** It takes the full text of the nine lab rows in the invariants
   table (about 9.7 KB): yardstick, event corrections, promotion, lab parameters, typed space,
   planner, campaigns, objectives, write-tool token. Its `paths:` cover the lab code and config.
2. **`CLAUDE.md` keeps a short rule for each**, ending in `→ .claude/rules/lab.md`. The short row
   keeps every prohibition; only mechanism, history and reasons move.
3. **`AGENTS.md` becomes a short, versioned pointer**: read `CLAUDE.md`, then the
   `.claude/rules/` files whose `paths:` match the files being changed. The current file is
   untracked, so it is backed up outside the repository before being replaced.
4. **`invariant-reviewer`**: "sono dieci" becomes a count-free instruction, since the number of
   rule files changes.

## PR 2: spec, skills, agent

### Skill `limen-spec`

Input: an issue number or a description. Output:
`docs/superpowers/specs/YYYY-MM-DD-<slug>-design.md`, the path superpowers already uses.

It reads the issue, the code and the matching rules, and asks the user only what those cannot
answer. It complements `superpowers:brainstorming`: brainstorming settles what to build,
`limen-spec` fixes the format of the written design. The template has:

- intent, linked issue and epic;
- scenarios with Given/When/Then acceptance checks;
- requirements `FR-001`… and measurable success criteria `SC-001`…;
- edge cases, always including missing data ("not measured" is never "no hazard");
- invariants touched, by row name;
- approaches considered, non-goals, assumptions;
- open points as `[NEEDS CLARIFICATION: …]`. None may remain when the plan starts.

Plans still come from `superpowers:writing-plans`. Each task adds a line `Covers: FR-001, SC-002`.

### Skill `limen-converge`

| Mode | When | Checks | Writes |
|---|---|---|---|
| `plan` | before code | requirements without a task, tasks without a requirement, vague or conflicting requirements, open points | nothing |
| `code` | before the PR | every requirement against the code and tests | missing work, appended to the plan as new tasks |

It delegates the reading to `spec-reviewer`, checks the findings, and reports. It never edits
the spec or the code, and never rewrites existing tasks. If the spec is missing it stops and says so.

### Agent `spec-reviewer`

`sonnet`, effort high, read-only (`disallowedTools: Edit, Write, NotebookEdit`). It is a checklist
review with narrow scope, the same class as `migration-reviewer`. For each requirement it returns
`covered`, `partial`, `missing` or `contradicts`, with `file:line` evidence, plus any
`unrequested` work. A ticked task is not evidence. A requirement it could not verify is reported
as `not verified`, never as covered.

### `CLAUDE.md` and `.gitignore`

- New section "Specs": when one is needed, where it lives, who checks it.
- Rows for the two skills and the agent in the existing tables.
- `.gitignore` exceptions for both skills; without them they would silently stay unversioned.

## When a spec is required

- **Yes:** a new feature, or a change crossing several areas (e.g. engine + API + SPA).
- **No:** bug fixes, dependency updates, text, and measurements that change no behaviour.

There is no CI gate. The first real use is the next issue that qualifies.

## Verification

- **PR 1:** a row-by-row comparison shows that each of the nine rules is complete in `lab.md` and
  that its short row keeps every prohibition; `invariant-reviewer` runs on the diff; every path
  in `AGENTS.md` and every `paths:` glob matches real files.
- **PR 2:** `git check-ignore` confirms both skills are versioned. `limen-converge code` runs on a
  delivered plan with a spec (`2026-12-08-limen-core-lab`) and must return evidence for each
  goal. A copy of a spec with one invented requirement must report it as `missing`.
- **Both:** `make check` passes, including the documentation link check.

## Left to the builder

Exact wording of the short rows and prompts, the `paths:` globs, and the template layout.
