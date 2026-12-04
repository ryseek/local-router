"""Admin CRUD + discover + health for inference-server upstreams (`/api/upstreams`)."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..catalog import discovered_metadata
from ..db import get_session
from ..errors import RouterError
from ..models import Model, Upstream
from ..schemas import (
    DiscoverResult,
    HealthResult,
    ModelOut,
    UpstreamCreate,
    UpstreamOut,
    UpstreamPatch,
)
from ..upstreams import drop_client, get_client

router = APIRouter(prefix="/upstreams", tags=["admin"])


async def _get_upstream(session: AsyncSession, upstream_id: uuid.UUID) -> Upstream:
    upstream = await session.get(Upstream, upstream_id)
    if upstream is None:
        raise RouterError(404, "upstream not found")
    return upstream


async def _models_by_upstream(
    session: AsyncSession, upstream_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[Model]]:
    grouped: dict[uuid.UUID, list[Model]] = {uid: [] for uid in upstream_ids}
    if not upstream_ids:
        return grouped
    result = await session.execute(
        select(Model).where(Model.upstream_id.in_(upstream_ids)).order_by(Model.model_id)
    )
    for model in result.scalars():
        grouped[model.upstream_id].append(model)
    return grouped


def _to_out(upstream: Upstream, models: list[Model]) -> UpstreamOut:
    return UpstreamOut(
        id=upstream.id,
        name=upstream.name,
        base_url=upstream.base_url,
        has_api_key=upstream.api_key is not None,
        enabled=upstream.enabled,
        native_token_stream=upstream.native_token_stream,
        created_at=upstream.created_at,
        models=[ModelOut.model_validate(m) for m in models],
    )


@router.get("", response_model=list[UpstreamOut])
async def list_upstreams(
    session: AsyncSession = Depends(get_session),
) -> list[UpstreamOut]:
    result = await session.execute(select(Upstream).order_by(Upstream.name))
    upstreams = list(result.scalars())
    grouped = await _models_by_upstream(session, [u.id for u in upstreams])
    return [_to_out(u, grouped[u.id]) for u in upstreams]


@router.post("", response_model=UpstreamOut, status_code=201)
async def create_upstream(
    body: UpstreamCreate, session: AsyncSession = Depends(get_session)
) -> UpstreamOut:
    existing = await session.execute(
        select(Upstream).where(Upstream.name == body.name)
    )
    if existing.scalars().first() is not None:
        raise RouterError(409, f"upstream '{body.name}' already exists")
    upstream = Upstream(
        name=body.name,
        base_url=body.base_url,  # normalized (trailing '/' stripped) by the schema
        api_key=body.api_key,
        enabled=body.enabled,
        native_token_stream=body.native_token_stream,
    )
    session.add(upstream)
    await session.flush()
    await session.refresh(upstream)
    return _to_out(upstream, [])


@router.patch("/{upstream_id}", response_model=UpstreamOut)
async def patch_upstream(
    upstream_id: uuid.UUID,
    body: UpstreamPatch,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> UpstreamOut:
    upstream = await _get_upstream(session, upstream_id)
    fields = body.model_fields_set

    for required in ("name", "base_url", "enabled", "native_token_stream"):
        if required in fields and getattr(body, required) is None:
            raise RouterError(422, f"'{required}' cannot be null")

    connection_changed = False
    if "name" in fields and body.name != upstream.name:
        dup = await session.execute(
            select(Upstream).where(Upstream.name == body.name, Upstream.id != upstream_id)
        )
        if dup.scalars().first() is not None:
            raise RouterError(409, f"upstream '{body.name}' already exists")
        upstream.name = body.name
    if "base_url" in fields and body.base_url != upstream.base_url:
        upstream.base_url = body.base_url
        connection_changed = True
    if "api_key" in fields and body.api_key != upstream.api_key:
        upstream.api_key = body.api_key
        connection_changed = True
    if "enabled" in fields:
        upstream.enabled = bool(body.enabled)
    if "native_token_stream" in fields:
        upstream.native_token_stream = bool(body.native_token_stream)

    await session.flush()
    await session.refresh(upstream)
    if connection_changed:
        await drop_client(request.app, upstream.id)

    grouped = await _models_by_upstream(session, [upstream.id])
    return _to_out(upstream, grouped[upstream.id])


@router.delete("/{upstream_id}", status_code=204)
async def delete_upstream(
    upstream_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> Response:
    upstream = await _get_upstream(session, upstream_id)
    await session.delete(upstream)
    await session.flush()
    await drop_client(request.app, upstream_id)
    return Response(status_code=204)


def _auth_headers(upstream: Upstream) -> dict[str, str]:
    if upstream.api_key:
        return {"authorization": f"Bearer {upstream.api_key}"}
    return {}


async def _fetch_model_list(
    request: Request, upstream: Upstream
) -> tuple[object | None, int, str | None]:
    """GET {base_url}/v1/models with the discover timeout.

    Uses the pooled registry (honors `app.state.client_factory`, so tests inject
    MockTransport clients) with a per-request timeout override: the pooled read
    timeout (600 s) is far too long for a liveness probe. Transport/HTTP/parse
    failures are reported via `error`, never raised as 5xx.

    Returns (payload, latency_ms, error).
    """
    settings = request.app.state.settings
    client = await get_client(request.app, upstream)
    timeout = httpx.Timeout(settings.discover_timeout_s)
    started = time.perf_counter()
    try:
        resp = await client.get(
            "/v1/models", timeout=timeout, headers=_auth_headers(upstream)
        )
    except httpx.HTTPError as exc:
        return None, 0, f"{type(exc).__name__}: {exc}"
    latency_ms = int(round((time.perf_counter() - started) * 1000))
    if resp.status_code >= 400:
        return None, latency_ms, f"HTTP {resp.status_code}"
    try:
        return resp.json(), latency_ms, None
    except ValueError:
        return None, latency_ms, "invalid JSON from /v1/models"


@router.post("/{upstream_id}/health", response_model=HealthResult)
async def health_check(
    upstream_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> HealthResult:
    upstream = await _get_upstream(session, upstream_id)
    _payload, latency_ms, error = await _fetch_model_list(request, upstream)
    if error is not None:
        return HealthResult(ok=False, error=error)
    return HealthResult(ok=True, latency_ms=latency_ms)


@router.post("/{upstream_id}/discover", response_model=DiscoverResult)
async def discover_models(
    upstream_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> DiscoverResult:
    upstream = await _get_upstream(session, upstream_id)
    payload, _latency, error = await _fetch_model_list(request, upstream)
    if error is not None:
        return DiscoverResult(ok=False, error=error)

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return DiscoverResult(ok=False, error="'data' missing from /v1/models response")
    requested: list[str] = []
    metadata: dict[str, dict] = {}
    for item in data:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            if item["id"] not in requested:
                requested.append(item["id"])
                metadata[item["id"]] = discovered_metadata(item)

    result = await session.execute(
        select(Model).where(Model.upstream_id == upstream.id)
    )
    existing = {m.model_id: m for m in result.scalars()}
    requested_set = set(requested)
    now = datetime.now(timezone.utc)

    added: list[str] = []
    updated: list[str] = []
    for model_id in requested:
        row = existing.get(model_id)
        if row is None:
            session.add(
                Model(upstream_id=upstream.id, model_id=model_id, discovered_at=now, **metadata[model_id])
            )
            added.append(model_id)
        else:
            # Preserve existing manual settings; discovery seeds new models only.
            row.discovered_at = now
            updated.append(model_id)

    removed: list[str] = []
    for model_id, row in existing.items():
        if model_id not in requested_set:
            await session.delete(row)
            removed.append(model_id)

    await session.flush()
    return DiscoverResult(ok=True, added=added, updated=updated, removed=removed)
