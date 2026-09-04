"""GET /v1/models — OpenAI list shape built from the DB catalog (never live-probed).

A model served by N enabled upstreams appears N times, one entry per
(model, upstream) pair.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..models import Model, Upstream

router = APIRouter()


@router.get("/models")
async def list_models(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (
        (
            await session.execute(
                select(Model, Upstream)
                .join(Upstream, Upstream.id == Model.upstream_id)
                .where(Upstream.enabled.is_(True))
                .order_by(Model.model_id, Upstream.name)
            )
        )
        .all()
    )
    return {
        "object": "list",
        "data": [
            {
                "id": model.model_id,
                "object": "model",
                "created": int(upstream.created_at.timestamp()),
                "owned_by": upstream.name,
            }
            for model, upstream in rows
        ],
    }
