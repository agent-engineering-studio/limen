---
name: limen-converge
description: Checks a Limen change against its spec, requirement by requirement. Mode "plan", before the code, finds requirements no task covers; mode "code", before the PR, finds requirements the code does not meet and appends the missing work to the plan. Use after writing a plan, before opening a PR for a change that has a spec, when the user asks "abbiamo fatto tutto?", "il codice rispetta la specifica?", "cosa manca rispetto alla spec", or invokes /limen-converge. It complements invariant-reviewer, which checks the rules, not the requirements.
---

# limen-converge

Argument: `plan` or `code`, optionally followed by the spec path. With no mode, use `plan` if the
branch changes no code yet, else `code`. With no path, use the spec this branch adds or its plan
names; if several fit, ask.

If the spec or the plan is missing, stop and say which one. Do not infer requirements from the
code: that would only prove that the code does what it does.

## Mode `plan`: before the code

Read the spec and the plan yourself. Report:

- requirements with no task, and tasks with no requirement and no reason;
- vague, duplicate or conflicting requirements;
- open `[NEEDS CLARIFICATION]` points, or a spec whose status is still draft;
- tasks that contradict the spec or an invariant.

Write nothing. An uncovered requirement or an open point must be settled before the code starts.

## Mode `code`: before the PR

1. Give the `spec-reviewer` agent the spec path, the plan path and the base branch. Do not tell it
   what you think is done.
2. Open the evidence of every verdict, `covered` included: a `covered` whose lines do not show it is
   downgraded. Correct a wrong verdict, and say so.
3. Append the confirmed gaps to the end of the plan:

   ```markdown
   ## Convergence YYYY-MM-DD

   - [ ] <what to do>. Covers: FR-003 (partial)
   ```

   Only append. Never edit, tick, renumber or delete an existing task. With no gaps, leave the
   plan unchanged.
4. Report to the user in their language: the table of verdicts, what was appended, the
   unrequested work, the covered items with no test, and what could not be verified.

Never edit the spec or the code here. If the code is right and the spec is wrong, say so and let
the user decide. `not verified` is not `covered`: list each one in the PR with what
will settle it (a run, a deploy, a measurement).

After the gaps are closed, run it again. The rules are a separate check: `invariant-reviewer`.

---
Adapted from the ideas of [github/spec-kit](https://github.com/github/spec-kit) (MIT).
