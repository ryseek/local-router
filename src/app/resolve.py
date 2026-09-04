"""Model -> upstream resolver with in-process round-robin."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .errors import RouterError
from .models import Model, Upstream
from .upstreams import get_client

if TYPE_CHECKING:
    from fastapi import FastAPI


async def resolve(
    app: "FastAPI", session: AsyncSession, model: str
) -> tuple[Upstream, httpx.AsyncClient]:
    """Pick an enabled upstream serving `model` (round-robin) plus its pooled client.

    Candidates are ordered by upstream name so round-robin is stable; the
    rotation counter lives in `app.state.rr` (in-process only, no persistence).
    """
    candidates = (
        (
            await session.execute(
                select(Upstream)
                .join(Model, Model.upstream_id == Upstream.id)
                .where(Model.model_id == model, Upstream.enabled.is_(True))
                .order_by(Upstream.name)
            )
        )
        .scalars()
        .all()
    )
    if not candidates:
        raise RouterError(
            404, f"The model '{model}' does not exist", code="model_not_found"
        )
    counters: dict[str, int] = app.state.rr
    idx = counters.get(model, 0)
    counters[model] = idx + 1
    upstream = candidates[idx % len(candidates)]
    client = await get_client(app, upstream)
    return upstream, client
