# Limen: guide for coding agents

This file is a pointer. The project rules live in one place and are not repeated here.

Before any change:

1. Read [`CLAUDE.md`](./CLAUDE.md) in full. It binds every agent, not only Claude Code.
   Its "Locked invariants" table must never be violated.
2. Read the files in `.claude/rules/` whose `paths:` header matches the files you will
   change. Claude Code loads them by itself; other agents must open them. When a table row
   ends in `→ .claude/rules/<area>.md`, read that file before touching what the row covers.
3. On a new machine or a new session, read [`docs/HANDOFF.md`](./docs/HANDOFF.md).

Project skills are in `.claude/skills/<name>/SKILL.md`: open the file and follow it when the
task matches its description. Sub-agent prompts are in `.claude/agents/`.

If this file and `CLAUDE.md` ever disagree, `CLAUDE.md` wins. Change the rules there, not here.
