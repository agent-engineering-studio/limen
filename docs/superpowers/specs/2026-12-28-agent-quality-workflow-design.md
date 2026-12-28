# Agent quality workflow: checks that start by themselves, a bug path, a tiered review

Date: 2026-12-28. Status: approved 2026-12-28.

## Intent

The rules are good but almost nothing starts by itself. Measured on 2026-12-28 on this Mac:

- `gate-runner` was used once, against about 65 `gh pr create` commands;
- 21 of 171 finished PR runs of CI were red, 15 of them on integration tests not run locally;
- 37 of the 267 fix commits on code since October carry no test file;
- `CLAUDE.md` is 492 lines, against the 200 the Claude Code documentation recommends.

Sources: the `bug` extension of [github/spec-kit](https://github.com/github/spec-kit) (MIT) for the
assess, fix, verify split; the GitHub post "More agents, fewer blind spots" (2026-11-30) for
independent reviewers on different models and an aggregator that checks each finding. spec-kit is
not installed, as decided on 2026-12-26.

## Requirements

Gate:

- **FR-001**: `scripts/gate.sh full` MUST run every check CI requires on a PR (lint, format, types,
  unit and integration tests, coverage, doc links, the SPA and `satellite/` when touched), in
  parallel, and MUST list every failure. The documentation book and the Docker images stay in CI, and
  the gate says so when the diff touches them.
- **FR-002**: a skipped check MUST NOT count as green.

Hooks:

- **FR-003**: editing a migration already on `main` MUST be blocked.
- **FR-004**: a Python file edited by Claude MUST be checked by ruff at once.
- **FR-005**: `gh pr create` MUST be blocked unless the full gate passed on exactly the content being
  proposed and the reviewers its tier asks for have finished on it. After a review, a
  fix of at most 60 lines in files the reviewer saw keeps the review valid; tests and texts are free,
  `config/` and migrations have no margin.
- **FR-006**: a fix commit that changes code with no test MUST produce a warning that asks for the
  test or the reason.
- **FR-007**: a hook that breaks MUST NOT stop work, except the two that block (FR-003, FR-005),
  which say how to go on.

Bugs:

- **FR-008**: a bug MUST get a cause with `file:line` evidence, by a read-only agent, before a fix.
  When the cause is already visible and the fix is a few lines, the main session does it.
- **FR-009**: the test that reproduces a bug MUST be written before the fix, by an agent other than the fixer
  except in that small case, and a
  script MUST show it red on the base code and green on the fix.
- **FR-010**: a check that did not run MUST be reported as not run, never as verified.

Review:

- **FR-011**: the tier MUST be computed from the changed files, not chosen by the model.
- **FR-012**: every finding MUST be checked against the code, unchanged files included, before it is
  reported or fixed.
- **FR-013**: a second reviewer on another model joins the top tier only if a trial on past bugs shows
  it finds more.

Instructions:

- **FR-014**: `CLAUDE.md` MUST get shorter with no invariant lost or changed.

## Edge cases

- **Docker or `node_modules` missing:** the part is `SALTATO`, the gate exits 3, no receipt (FR-002).
- **A change during or after the gate:** the receipt is tied to the content the gate started on, so it
  no longer matches; rewording a commit message keeps it (FR-005).
- **Documents only:** no reviewer is asked, the gate still is (FR-011).
- **The user wants the PR anyway:** `LIMEN_PR_SKIP="<reason>"` in front of the command, only with
  their consent (FR-005).
- **The user opens the PR from a terminal:** hooks act only on Claude; CI stays the last word.
- **"Not measured":** no effect on scores; no application code changes here.

## Success criteria

- **SC-001**: the full gate takes about two minutes on the development Mac.
- **SC-002**: each hook has tests for the case it blocks and the case it lets through.
- **SC-003**: over the next 50 PR runs, fewer than 12 % red (21 of 171 before). Read with
  `gh run list --workflow ci.yml --event pull_request`.
- **SC-004**: fix commits on code without a test below 14 % (37 of 267 before).

## Invariants touched

| Row in `CLAUDE.md` | How this change respects it |
|---|---|
| Quality gates | `make check` stays the gate and gains the format check CI already had |
| Migrations | the immutability rule is now also enforced by a hook |

## Approaches

| Approach | Trade-off | Outcome |
|---|---|---|
| Command hooks plus a receipt | Deterministic and testable; the hook names the agent, Claude starts it | Chosen |
| `type: "agent"` hooks | Start an agent directly, but experimental, and not our sub-agents | Rejected |
| Block every commit | Safest, but slows small steps | Rejected: the PR is the gate |

## Non-goals

CI jobs, thresholds, application code; the untracked Codex copies; commit, push and merge without
the user's yes.

## Open points

None: the second reviewer is settled by the trial of FR-013.
