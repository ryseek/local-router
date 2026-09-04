"""Per-upstream httpx.AsyncClient registry on app.state.

`app.state.client_factory(upstream) -> httpx.AsyncClient` is the seam:
production builds a real client; tests inject httpx.MockTransport clients.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Callable

import httpx

from .config import Settings
from .models import Upstream

if TYPE_CHECKING:
    from fastapi import FastAPI

ClientFactory = Callable[[Upstream], httpx.AsyncClient]


def default_client_factory(settings: Settings) -> ClientFactory:
    def factory(upstream: Upstream) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=upstream.base_url,
            timeout=httpx.Timeout(
                connect=settings.upstream_connect_timeout_s,
                read=settings.upstream_read_timeout_s,
                write=30,
                pool=10,
            ),
        )

    return factory


async def get_client(app: "FastAPI", upstream: Upstream) -> httpx.AsyncClient:
    clients: dict[uuid.UUID, httpx.AsyncClient] = app.state.upstream_clients
    client = clients.get(upstream.id)
    if client is None:
        client = app.state.client_factory(upstream)
        clients[upstream.id] = client
    return client


async def drop_client(app: "FastAPI", upstream_id: uuid.UUID) -> None:
    """Close + remove a pooled client (after base_url/api_key change or deletion)."""
    client = app.state.upstream_clients.pop(upstream_id, None)
    if client is not None:
        await client.aclose()


async def close_all(app: "FastAPI") -> None:
    for upstream_id in list(app.state.upstream_clients):
        await drop_client(app, upstream_id)
