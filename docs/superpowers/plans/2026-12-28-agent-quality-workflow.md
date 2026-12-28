# Plan: agent quality workflow

Spec: `docs/superpowers/specs/2026-12-28-agent-quality-workflow-design.md`. One PR per task, in order.

- [ ] **1. One gate.** `scripts/gate.sh`, `make check`, `gate-runner`, the nightly test that ran two
  real steps. Covers: FR-001, FR-002, SC-001.
- [ ] **2. Hooks.** `.claude/settings.json`, `.claude/hooks/`, tests in `tests/unit/test_claude_hooks.py`.
  Covers: FR-003, FR-004, FR-005, FR-006, FR-007, FR-011, SC-002.
- [ ] **3. Bugs.** Skill `limen-bugfix`, agents `bug-investigator` and `test-writer`,
  `scripts/red_green.sh`. Covers: FR-008, FR-009, FR-010.
- [ ] **4. Review.** Skill `limen-review` and the trial on past bugs. Covers: FR-012, FR-013.
- [ ] **5. Shorter `CLAUDE.md`.** Covers: FR-014.

SC-003 and SC-004 are read after the next 50 PR runs. Covers: SC-003, SC-004.
