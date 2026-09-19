"""Stats + request-log read API (`/api/stats/*`, `/api/requests*`)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..errors import RouterError
from ..models import RequestLog
from ..schemas import RequestLogOut, RequestLogPage, SavingsStats, SeriesPoint, StatsSummary, ServerCacheStats, UsageDay, UsageErrorRow, UsageModelStat, UsageOverview, UsageUpstreamStat
from . import queries
from .server_cache import server_cache_summary

router = APIRouter(tags=["stats"])

@router.get("/stats/live")
async def live_stats(request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return request.app.state.live_streams.snapshot()


Window = Literal["1h", "24h", "7d", "30d"]


@router.get("/stats/savings", response_model=SavingsStats)
async def stats_savings(
    window: Annotated[Window, Query()] = "24h",
    session: AsyncSession = Depends(get_session),
) -> SavingsStats:
    return SavingsStats(**await queries.savings(session, window))


@router.get("/stats/server-cache", response_model=list[ServerCacheStats])
async def server_cache(
    response: Response,
    window: Annotated[Window, Query()] = "24h",
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    response.headers["Cache-Control"] = "no-store"
    return await server_cache_summary(session, window)


@router.get("/stats/summary", response_model=StatsSummary)
async def stats_summary(
    window: Annotated[Window, Query()] = "24h",
    session: AsyncSession = Depends(get_session),
) -> StatsSummary:
    return StatsSummary(**await queries.summary(session, window))


@router.get("/stats/series", response_model=list[SeriesPoint])
async def stats_series(
    window: Annotated[Window, Query()] = "24h",
    by: Annotated[Literal["model", "upstream"], Query()] = "model",
    session: AsyncSession = Depends(get_session),
) -> list[SeriesPoint]:
    return [SeriesPoint(**row) for row in await queries.series(session, window, by)]


# ------------------------------------------------------------- usage dashboard
# Lifetime aggregates for the requests-section usage view; the daily series is
# capped at a year so the heatmap grid stays bounded.


@router.get("/stats/usage/overview", response_model=UsageOverview)
async def stats_usage_overview(
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> UsageOverview:
    response.headers["Cache-Control"] = "no-store"
    return UsageOverview(**await queries.usage_overview(session))


@router.get("/stats/usage/daily", response_model=list[UsageDay])
async def stats_usage_daily(
    response: Response,
    days: Annotated[int, Query(ge=1, le=366)] = 365,
    session: AsyncSession = Depends(get_session),
) -> list[UsageDay]:
    response.headers["Cache-Control"] = "no-store"
    return [UsageDay(**row) for row in await queries.usage_daily(session, days)]


@router.get("/stats/usage/models", response_model=list[UsageModelStat])
async def stats_usage_models(
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> list[UsageModelStat]:
    response.headers["Cache-Control"] = "no-store"
    return [UsageModelStat(**row) for row in await queries.usage_by_model(session)]


@router.get("/stats/usage/upstreams", response_model=list[UsageUpstreamStat])
async def stats_usage_upstreams(
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> list[UsageUpstreamStat]:
    response.headers["Cache-Control"] = "no-store"
    return [UsageUpstreamStat(**row) for row in await queries.usage_by_upstream(session)]


@router.get("/stats/usage/errors", response_model=list[UsageErrorRow])
async def stats_usage_errors(
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> list[UsageErrorRow]:
    response.headers["Cache-Control"] = "no-store"
    return [UsageErrorRow(**row) for row in await queries.usage_errors(session)]


def _encode_cursor(created_at: datetime, log_id: uuid.UUID) -> str:
    # UTC 'Z' form: isoformat()'s '+00:00' offset would need %-encoding in a
    # query string ('+' decodes to space); 'Z' is always safe.
    ts = created_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return f"{ts},{log_id}"


def _decode_cursor(raw: str) -> tuple[datetime, uuid.UUID]:
    ts_s, _, id_s = raw.rpartition(",")
    try:
        ts = datetime.fromisoformat(ts_s)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return ts, uuid.UUID(id_s)
    except ValueError as exc:
        raise RouterError(400, f"invalid cursor: {exc}") from exc


@router.get("/requests", response_model=RequestLogPage)
async def list_requests(
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    cursor: str | None = None,
    model: str | None = None,
    upstream_id: uuid.UUID | None = None,
    outcome: str | None = None,
    endpoint: str | None = None,
    stream: bool | None = None,
    modality: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> RequestLogPage:
    cursor_tuple = _decode_cursor(cursor) if cursor is not None else None
    # Fetch limit+1: presence of the extra row is what makes next_cursor non-null.
    stmt = queries.requests_query(
        model=model,
        upstream_id=upstream_id,
        outcome=outcome,
        endpoint=endpoint,
        stream=stream,
        modality=modality,
        cursor=cursor_tuple,
        limit=limit + 1,
    )
    rows = list((await session.execute(stmt)).scalars())
    has_more = len(rows) > limit
    page = rows[:limit]
    return RequestLogPage(
        items=[RequestLogOut.model_validate(r) for r in page],
        next_cursor=(
            _encode_cursor(page[-1].created_at, page[-1].id) if has_more and page else None
        ),
    )


@router.get("/requests/{log_id}", response_model=RequestLogOut)
async def get_request(
    log_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> RequestLogOut:
    row = await session.get(RequestLog, log_id)
    if row is None:
        raise RouterError(404, "request not found")
    return RequestLogOut.model_validate(row)
