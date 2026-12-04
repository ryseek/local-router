"""Testing contract: alembic-backed DB fixture, ASGI client, fake upstream transport.

Everything later phases depend on lives here:
- DATABASE_URL env (default router_test), session-scoped `alembic upgrade head`,
  per-test TRUNCATE.
- `client` (plain ASGI app) and `make_client(client_factory=...)` fixtures.
- `make_upstream_transport(...)` -> httpx.MockTransport faking an OpenAI upstream.
- seeding helpers add_upstream / add_model / add_request_log.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest
from sqlalchemy import text as sa_text

from app.db import dispose_all, session_scope
from app.main import create_app
from app.models import Model, RequestLog, Upstream
from app.upstreams import close_all

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://router:router@localhost:5432/router_test")

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def _migrate():
    subprocess.run(
        ["alembic", "upgrade", "head"], cwd=ROOT, check=True, env=dict(os.environ)
    )
    yield


@pytest.fixture(autouse=True)
async def _clean_db(_migrate):
    async with session_scope() as s:
        await s.execute(
            sa_text("TRUNCATE request_logs, models, upstreams RESTART IDENTITY CASCADE")
        )
    yield
    # pytest-asyncio gives each test its own loop; pooled connections are
    # loop-bound, so drop all engines between tests.
    await dispose_all()


@pytest.fixture
async def client():
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
    await close_all(app)


@pytest.fixture
async def make_client():
    """`make_client(client_factory=...) -> (httpx.AsyncClient, FastAPI)`."""
    made: list[tuple[httpx.AsyncClient, Any]] = []

    def factory(
        client_factory: Callable[[Upstream], httpx.AsyncClient] | None = None,
    ) -> tuple[httpx.AsyncClient, Any]:
        app = create_app(client_factory=client_factory)
        c = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        )
        made.append((c, app))
        return c, app

    yield factory
    for c, app in made:
        await c.aclose()
        await close_all(app)


class _ChunkStream(httpx.AsyncByteStream):
    """Async chunk source with inter-chunk delay so disconnects are testable."""

    def __init__(self, chunks: list[bytes], delay: float) -> None:
        self._chunks = chunks
        self._delay = delay

    async def __aiter__(self):
        for i, chunk in enumerate(self._chunks):
            if i and self._delay:
                await asyncio.sleep(self._delay)
            yield chunk


def _build_upstream_transport(
    chunks: list[bytes] | None = None,
    json_body: dict | None = None,
    status: int = 200,
    delay: float = 0.0,
) -> httpx.MockTransport:
    """Fake OpenAI-compatible upstream.

    - POST /v1/chat/completions and /v1/responses: if `chunks` given, replies
      text/event-stream streaming those raw bytes; else JSON `json_body`
      (default minimal chat completion with usage).
    - GET /v1/models: JSON `json_body` (default empty catalog).
    - `status` overrides the response status for POSTs (error body = json_body).
    - `.requests`: every proxied httpx.Request, for assertions.
    """
    transport = None

    async def handler(request: httpx.Request) -> httpx.Response:
        transport.requests.append(request)  # type: ignore[union-attr]
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(200, json=json_body or {"object": "list", "data": []})
        if chunks:
            return httpx.Response(
                status,
                headers={"content-type": "text/event-stream"},
                stream=_ChunkStream(chunks, delay),
            )
        if status >= 400 and json_body is not None:
            return httpx.Response(status, json=json_body)
        body = json_body or {
            "id": "cmpl-fake",
            "object": "chat.completion",
            "choices": [
                {"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2},
        }
        return httpx.Response(status, json=body)

    transport = httpx.MockTransport(handler)
    transport.requests = []  # type: ignore[attr-defined]
    return transport


@pytest.fixture
def make_upstream_transport():
    return _build_upstream_transport


@pytest.fixture
async def add_upstream():
    async def add(
        name: str = "upstream-1",
        base_url: str = "http://fake-upstream",
        api_key: str | None = None,
        enabled: bool = True,
        native_token_stream: bool = False,
    ) -> Upstream:
        obj = Upstream(
            name=name, base_url=base_url, api_key=api_key, enabled=enabled,
            native_token_stream=native_token_stream,
        )
        async with session_scope() as s:
            s.add(obj)
            await s.flush()
            await s.refresh(obj)
        return obj

    return add


@pytest.fixture
async def add_model():
    async def add(upstream: Upstream, model_id: str = "model-1", **caps: Any) -> Model:
        obj = Model(upstream_id=upstream.id, model_id=model_id, **caps)
        async with session_scope() as s:
            s.add(obj)
            await s.flush()
            await s.refresh(obj)
        return obj

    return add


@pytest.fixture
async def add_request_log():
    async def add(**kw: Any) -> RequestLog:
        kw.setdefault("endpoint", "chat")
        kw.setdefault("requested_model", "model-1")
        kw.setdefault("stream", False)
        kw.setdefault("outcome", "ok")
        kw.setdefault("token_source", "none")
        kw.setdefault("duration_ms", 100)
        obj = RequestLog(**kw)
        async with session_scope() as s:
            s.add(obj)
            await s.flush()
            await s.refresh(obj)
        return obj

    return add
