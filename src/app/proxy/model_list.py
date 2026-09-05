"""GET /v1/models — OpenAI list shape built from the DB catalog (never live-probed).

A model served by N enabled upstreams appears N times, one entry per
(model, upstream) pair. Configured context limits are advertised as optional
OpenAI-compatible extensions so discovery clients can use the serving limit.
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
    return {"object": "list", "data": [_model_entry(model, upstream) for model, upstream in rows]}


def _model_entry(model: Model, upstream: Upstream) -> dict[str, Any]:
    modalities = ["text", "image"] if model.supports_vision else ["text"]
    entry: dict[str, Any] = {
        "id": model.model_id,
        "object": "model",
        "created": int(upstream.created_at.timestamp()),
        "owned_by": upstream.name,
        "name": model.model_id,
        "input_modalities": modalities,
        "output_modalities": ["text"],
        "architecture": {"input_modalities": modalities, "output_modalities": ["text"]},
        "supports_vision": model.supports_vision,
        "supports_reasoning": bool(model.reasoning_levels),
        "reasoning_levels": model.reasoning_levels,
        "supported_reasoning_efforts": model.reasoning_levels,
    }
    if model.reasoning_levels:
        entry["thinking"] = {"mode": "effort", "efforts": model.reasoning_levels}
    if model.context_length is not None and model.context_length > 0:
        entry.update(context_length=model.context_length, max_model_len=model.context_length)
    if model.max_output_tokens is not None and model.max_output_tokens > 0:
        output = min(model.max_output_tokens, entry.get("context_length", model.max_output_tokens))
        entry.update(max_output_tokens=output, max_completion_tokens=output, max_new_tokens=output)
        entry["top_provider"] = {"max_completion_tokens": output}
    if model.supports_tools is not None:
        entry.update(supports_tools=model.supports_tools, supports_function_calling=model.supports_tools)
    return entry
