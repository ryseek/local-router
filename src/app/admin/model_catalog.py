"""Model catalog: flat model list + manual capability edits (`/api/models`).

Capabilities (vision / reasoning levels / context) are display metadata only —
they never gate routing (see plan: avoids misconfiguration blocking valid traffic).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..errors import RouterError
from ..models import Model, Upstream
from ..schemas import ModelCatalogOut, ModelPatch

router = APIRouter(prefix="/models", tags=["admin"])


async def _catalog_row(session: AsyncSession, model_id: uuid.UUID) -> ModelCatalogOut:
    result = await session.execute(
        select(Model, Upstream.name)
        .join(Upstream, Upstream.id == Model.upstream_id)
        .where(Model.id == model_id)
    )
    row = result.first()
    if row is None:
        raise RouterError(404, "model not found")
    model, upstream_name = row
    return ModelCatalogOut(
        id=model.id,
        model_id=model.model_id,
        context_length=model.context_length,
        supports_vision=model.supports_vision,
        reasoning_levels=model.reasoning_levels,
        discovered_at=model.discovered_at,
        upstream_id=model.upstream_id,
        upstream_name=upstream_name,
    )


@router.get("", response_model=list[ModelCatalogOut])
async def list_models(
    session: AsyncSession = Depends(get_session),
) -> list[ModelCatalogOut]:
    result = await session.execute(
        select(Model, Upstream.name)
        .join(Upstream, Upstream.id == Model.upstream_id)
        .order_by(Model.model_id, Upstream.name)
    )
    out: list[ModelCatalogOut] = []
    for model, upstream_name in result:
        out.append(
            ModelCatalogOut(
                id=model.id,
                model_id=model.model_id,
                context_length=model.context_length,
                supports_vision=model.supports_vision,
                reasoning_levels=model.reasoning_levels,
                discovered_at=model.discovered_at,
                upstream_id=model.upstream_id,
                upstream_name=upstream_name,
            )
        )
    return out


@router.patch("/{model_id}", response_model=ModelCatalogOut)
async def patch_model(
    model_id: uuid.UUID,
    body: ModelPatch,
    session: AsyncSession = Depends(get_session),
) -> ModelCatalogOut:
    model = await session.get(Model, model_id)
    if model is None:
        raise RouterError(404, "model not found")

    fields = body.model_fields_set
    # context_length is nullable (null clears); the other two are NOT NULL columns.
    for required in ("supports_vision", "reasoning_levels"):
        if required in fields and getattr(body, required) is None:
            raise RouterError(422, f"'{required}' cannot be null")

    if "context_length" in fields:
        model.context_length = body.context_length
    if "supports_vision" in fields:
        model.supports_vision = bool(body.supports_vision)
    if "reasoning_levels" in fields:
        model.reasoning_levels = list(body.reasoning_levels or [])

    await session.flush()
    return await _catalog_row(session, model_id)
