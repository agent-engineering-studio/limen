"""``limen mcp-serve`` — start the limen-ops MCP server."""

from __future__ import annotations

import os

from limen.mcp.server import run_mcp_server


def trasporto() -> str:
    return os.getenv("LIMEN_MCP_TRANSPORT", "stdio").strip() or "stdio"


async def run() -> int:
    return await run_mcp_server(transport=trasporto())


def main() -> int:
    import asyncio

    return asyncio.run(run())


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
