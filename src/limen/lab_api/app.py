"""Il container ``lab-api`` (#866): la REST del laboratorio e ``limen-lab`` su ``/mcp``."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI

from limen.data.db import lifespan_pool
from limen.lab_api.rest import router


def crea_app(host: str) -> FastAPI:
    from limen.lab_api.mcp import costruisci
    from limen.mcp.server import _app_http

    mcp = costruisci()
    mcp_app = _app_http(mcp, host)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with lifespan_pool(), mcp.session_manager.run():
            yield

    app = FastAPI(title="limen-lab", lifespan=lifespan, docs_url="/docs", redoc_url=None)
    app.include_router(router)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"stato": "ok"}

    app.mount("/", mcp_app)
    return app


async def serve(host: str, port: int) -> int:
    import uvicorn

    await uvicorn.Server(uvicorn.Config(crea_app(host), host=host, port=port)).serve()
    return 0
