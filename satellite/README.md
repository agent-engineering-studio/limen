# limen-satellite

Estimates the flooded or burnt area of a municipality from Sentinel images after an event, with the
two published TerraMind models, on the CPU. Limen calls it over local HTTP; it knows nothing of Limen.

- How to turn it on: [docs/claude-mcp.md](../docs/claude-mcp.md)
- Requirements: [the spec](../docs/superpowers/specs/2026-12-27-satellite-on-request-design.md)
- Check that our images are worth those of the measure: `benchmarks/parity.py`

```bash
uv sync --all-groups
uv run pytest -q
```
