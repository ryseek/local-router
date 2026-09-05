from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .stats.server_cache import run_sampler
from .proxy.live import LiveStreams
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
        sampler = asyncio.create_task(run_sampler(app))
        try:
            yield
        finally:
            sampler.cancel()
            with suppress(asyncio.CancelledError):
                await sampler
            await close_all(app)

    app = FastAPI(title="local-router", lifespan=lifespan)
    app.state.settings = settings
    app.state.client_factory = client_factory or default_client_factory(settings)
    app.state.upstream_clients = {}
    app.state.rr = {}
    app.state.live_streams = LiveStreams()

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

    _mount_static(app, settings)

    return app


def _mount_static(app: FastAPI, settings: Settings) -> None:
    """Serve the built SPA: /assets mount + catch-all index.html fallback."""
    static_dir = Path(settings.static_dir)
    index = static_dir / "index.html"
    if not index.exists():
        @app.get("/")
        async def frontend_missing() -> dict:
            return {"detail": "frontend not built; run make build-web"}
        return

    assets = static_dir / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    root = static_dir.resolve()

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        if full_path.startswith(("api/", "v1/")):
            raise HTTPException(status_code=404)
        candidate = (root / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index)


app = create_app()
