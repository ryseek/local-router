from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Callable

from fastapi import FastAPI

from .config import Settings, get_settings
from .errors import install_handlers
from .upstreams import close_all, default_client_factory

if TYPE_CHECKING:
    import httpx

    from .models import Upstream


def create_app(
    settings: Settings | None = None,
    client_factory: "Callable[[Upstream], httpx.AsyncClient] | None" = None,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await close_all(app)

    app = FastAPI(title="local-router", lifespan=lifespan)
    app.state.settings = settings
    app.state.client_factory = client_factory or default_client_factory(settings)
    app.state.upstream_clients = {}
    app.state.rr = {}

    install_handlers(app)

    from .admin.model_catalog import router as model_catalog_router
    from .admin.upstreams import router as admin_upstreams_router
    from .proxy.chat import router as chat_router
    from .proxy.model_list import router as model_list_router
    from .proxy.responses import router as responses_router
    from .stats.api import router as stats_router

    app.include_router(chat_router, prefix="/v1")
    app.include_router(responses_router, prefix="/v1")
    app.include_router(model_list_router, prefix="/v1")
    app.include_router(admin_upstreams_router, prefix="/api")
    app.include_router(model_catalog_router, prefix="/api")
    app.include_router(stats_router, prefix="/api")

    @app.get("/api/health")
    async def health() -> dict:
        return {"status": "ok"}

    return app


app = create_app()
