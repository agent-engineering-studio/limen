# Spec Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** requirements written before the code, checked against it before the PR, on instruction files that are short and shared.

**Architecture:** PR 1 moves the lab invariants to a path-scoped rule file and turns `AGENTS.md` into a pointer. PR 2 adds two project skills and one read-only agent on top of the superpowers flow. No application code changes.

**Tech Stack:** Markdown, Claude Code skills, sub-agents and path-scoped rules.

**Spec:** `docs/superpowers/specs/2026-12-26-spec-workflow-design.md`

**Execution:** native, by the lead: invariants are never delegated. `invariant-reviewer` reviews each PR.

## Global Constraints

- New names, prompts, templates and files are in English; existing Italian files are not translated.
- No invariant, threshold, application code or CI gate changes.
- A short row keeps every prohibition; only mechanism, history and reasons move.
- No `specify` CLI, `.specify/` or `speckit-*` skills.
- Merging needs the user's explicit yes.

## Review Focus

- A prohibition lost while shortening a row: the agent editing from outside `paths:` never sees it (Task 1, step 4).
- A `paths:` glob that matches nothing: the rule silently never loads (Task 1, step 3).
- The untracked `AGENTS.md` in the main checkout blocks the pull after the merge (Task 2, step 1).
- A skill ignored by git: it works here and is missing everywhere else (Task 5, step 2).
- A requirement the reviewer could not check being reported as covered (Task 5, step 3).

---

## PR 1: instruction files (`docs/spec-workflow`)

### Task 1: lab invariants in their own rule file

**Files:** Create `.claude/rules/lab.md`; Modify `CLAUDE.md`, `.claude/agents/invariant-reviewer.md`

- [ ] **Step 1:** Create `lab.md` with `paths:` frontmatter, the usual two-line header, and the nine rows verbatim from `CLAUDE.md` (yardstick, event corrections, promotion, lab parameters, typed space, planner, campaigns, objectives, write-tool token).
- [ ] **Step 2:** Replace each row in `CLAUDE.md` with its short form, same topic name, ending in `→ .claude/rules/lab.md`.
- [ ] **Step 3:** Script check: every original row is in `lab.md` byte for byte; every glob matches at least one tracked file.
- [ ] **Step 4:** Compare each short row with its original, listing every "never", "only", "no" and default. None may be missing.
- [ ] **Step 5:** In `invariant-reviewer.md` replace the count of rule files with "nel dubbio, tutti". Commit.

### Task 2: `AGENTS.md` as a pointer

**Files:** Create `AGENTS.md` (tracked)

- [ ] **Step 1:** Copy the untracked `AGENTS.md` of the main checkout outside the repository.
- [ ] **Step 2:** Write the pointer: read `CLAUDE.md` whole; read the `.claude/rules/` files matching the change; where skills live. No rule is repeated in it.
- [ ] **Step 3:** Check that every path it names exists. Commit.

### Task 3: verify and open PR 1

- [ ] **Step 1:** `invariant-reviewer` on `origin/main...HEAD`; fix what it finds.
- [ ] **Step 2:** `make check` passes.
- [ ] **Step 3:** Push, open the PR ("Part of #618").

## PR 2: spec, skills, agent (`feat/spec-skills`, on top of PR 1)

### Task 4: `limen-spec`

**Files:** Create `.claude/skills/limen-spec/SKILL.md`, `.claude/skills/limen-spec/spec-template.md`

**Interfaces — Produces:** specs with `FR-NNN`, `SC-NNN`, `[NEEDS CLARIFICATION: …]`; plan tasks with a `Covers: FR-001, SC-002` line.

- [ ] **Step 1:** Write the template with the sections listed in the design.
- [ ] **Step 2:** Write the skill: gather, ask only what is open, write, self-check, hand to the user, then `superpowers:writing-plans`. Commit.

### Task 5: `limen-converge` and `spec-reviewer`

**Files:** Create `.claude/skills/limen-converge/SKILL.md`, `.claude/agents/spec-reviewer.md`; Modify `.gitignore`, `CLAUDE.md`

**Interfaces — Consumes:** the identifiers of Task 4. **Produces:** verdicts `covered`, `partial`, `missing`, `contradicts`, `not verified`; extra work `unrequested`.

- [ ] **Step 1:** Write the agent and the skill with modes `plan` and `code`.
- [ ] **Step 2:** Add the `.gitignore` exceptions; `git check-ignore` must print nothing for both skills.
- [ ] **Step 3:** Trial on `2026-12-08-limen-core-lab`, on a scratch copy of the spec with one invented requirement: it must come back `missing`, and each goal must carry `file:line` evidence or `not verified`.
- [ ] **Step 4:** Add the "Specs" section and the table rows to `CLAUDE.md`. Commit.

### Task 6: verify and open PR 2

- [ ] **Step 1:** `invariant-reviewer` on the diff, `make check`, push, open the PR ("Part of #618").
