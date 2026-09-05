"""Model catalog: flat model list + manual metadata edits (`/api/models`).

Capabilities and limits are discovery metadata —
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
        max_output_tokens=model.max_output_tokens,
        supports_tools=model.supports_tools,
        input_price_per_million=model.input_price_per_million,
        cached_input_price_per_million=model.cached_input_price_per_million,
        output_price_per_million=model.output_price_per_million,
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
                max_output_tokens=model.max_output_tokens,
                supports_tools=model.supports_tools,
                input_price_per_million=model.input_price_per_million,
                cached_input_price_per_million=model.cached_input_price_per_million,
                output_price_per_million=model.output_price_per_million,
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
    # Only vision and reasoning levels are NOT NULL; null clears other settings.
    for required in ("supports_vision", "reasoning_levels"):
        if required in fields and getattr(body, required) is None:
            raise RouterError(422, f"'{required}' cannot be null")

    context = body.context_length if "context_length" in fields else model.context_length
    output = body.max_output_tokens if "max_output_tokens" in fields else model.max_output_tokens
    if context is not None and output is not None and output > context:
        raise RouterError(422, "Max output tokens cannot exceed context length")
    for nullable in (
        "context_length", "max_output_tokens", "supports_tools",
        "input_price_per_million", "cached_input_price_per_million", "output_price_per_million",
    ):
        if nullable in fields:
            setattr(model, nullable, getattr(body, nullable))
    if "supports_vision" in fields:
        model.supports_vision = bool(body.supports_vision)
    if "reasoning_levels" in fields:
        model.reasoning_levels = list(body.reasoning_levels or [])

    await session.flush()
    return await _catalog_row(session, model_id)
