"""Read-only SQL aggregation over request_logs (stats API backend)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from ..models import RequestLog

# window -> (lookback, bucket width in seconds)
WINDOWS: dict[str, tuple[timedelta, int]] = {
    "1h": (timedelta(hours=1), 60),
    "24h": (timedelta(hours=24), 300),
    "7d": (timedelta(days=7), 3600),
    "30d": (timedelta(days=30), 3600),
}

_ERROR_OUTCOMES = ("upstream_error", "client_error", "router_error")


def _cutoff(window: str) -> datetime:
    lookback, _width = WINDOWS[window]
    return datetime.now(timezone.utc) - lookback


async def savings(session: AsyncSession, window: str) -> dict:
    """Apply current comparison prices to logged usage, matched by upstream/model.

    Cached input is a subset of prompt tokens; reasoning is already included in
    completion tokens. Unknown cache usage is priced as regular input. Missing
    token counts contribute zero; coverage counters make these limits visible.
    """
    result = await session.execute(text("""
        WITH priced_models AS (
            SELECT * FROM models
            WHERE input_price_per_million IS NOT NULL
              AND cached_input_price_per_million IS NOT NULL
              AND output_price_per_million IS NOT NULL
        ), usage AS (
            SELECT r.*, m.id IS NOT NULL AS priced,
                m.input_price_per_million, m.cached_input_price_per_million,
                m.output_price_per_million,
                GREATEST(COALESCE(r.prompt_tokens, 0), 0)
                    - LEAST(GREATEST(COALESCE(r.cached_prompt_tokens, 0), 0),
                            GREATEST(COALESCE(r.prompt_tokens, 0), 0)) AS read_tokens,
                LEAST(GREATEST(COALESCE(r.cached_prompt_tokens, 0), 0),
                      GREATEST(COALESCE(r.prompt_tokens, 0), 0)) AS cached_tokens
            FROM request_logs r
            LEFT JOIN priced_models m
                ON m.upstream_id = r.upstream_id AND m.model_id = r.requested_model
            WHERE r.created_at >= :cutoff
        ), totals AS (
            SELECT
                (SELECT count(*) FROM priced_models) AS configured_models,
                count(*) AS requests,
                count(*) FILTER (WHERE priced) AS priced_requests,
                count(*) FILTER (WHERE NOT priced) AS unpriced_requests,
                count(*) FILTER (WHERE priced AND prompt_tokens > 0
                                AND cached_prompt_tokens IS NULL) AS unknown_cache_requests,
                count(*) FILTER (WHERE priced AND (prompt_tokens IS NULL
                                OR completion_tokens IS NULL)) AS missing_token_requests,
                count(*) FILTER (WHERE priced AND token_source IN ('estimated', 'mixed')) AS estimated_token_requests,
                COALESCE(sum(read_tokens) FILTER (WHERE priced), 0) AS input_tokens,
                COALESCE(sum(cached_tokens) FILTER (WHERE priced), 0) AS cached_input_tokens,
                COALESCE(sum(GREATEST(completion_tokens, 0)) FILTER (WHERE priced), 0) AS output_tokens,
                COALESCE(sum(read_tokens * input_price_per_million), 0) / 1000000 AS input_cost,
                COALESCE(sum(cached_tokens * cached_input_price_per_million), 0) / 1000000 AS cached_input_cost,
                COALESCE(sum(GREATEST(completion_tokens, 0) * output_price_per_million), 0) / 1000000 AS output_cost
            FROM usage
        )
        SELECT *, input_cost + cached_input_cost + output_cost AS total_cost FROM totals
    """), {"cutoff": _cutoff(window)})
    return dict(result.mappings().one())


async def summary(session: AsyncSession, window: str) -> dict:
    """Counts + sums + percentile_cont aggregates (NULL-aware).

    percentile_cont/avg ignore NULLs and return NULL for an empty window;
    token sums treat NULL as 0 via COALESCE.
    """
    sql = """
        SELECT
            count(*)                                                        AS requests,
            count(*) FILTER (WHERE outcome = 'ok')                          AS ok,
            count(*) FILTER (WHERE outcome = ANY(:errors))                  AS errors,
            count(*) FILTER (WHERE outcome = 'cancelled')                   AS cancelled,
            COALESCE(sum(prompt_tokens), 0)                                 AS prompt_tokens,
            COALESCE(sum(completion_tokens), 0)                             AS completion_tokens,
            COALESCE(sum(reasoning_tokens), 0)                              AS reasoning_tokens,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY prefill_tps) AS prefill_tps_p50,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY uncached_prefill_tps) AS uncached_prefill_tps_p50,
            avg(prefill_tps) AS prefill_tps_avg,
            avg(uncached_prefill_tps) AS uncached_prefill_tps_avg,
            COALESCE(sum(cached_prompt_tokens), 0) AS cached_prompt_tokens,
            COALESCE(sum(uncached_prompt_tokens), 0) AS uncached_prompt_tokens,
            count(*) FILTER (WHERE cached_prompt_tokens > 0) AS cache_hits,
            count(*) FILTER (WHERE cached_prompt_tokens = 0) AS cache_misses,
            count(*) FILTER (WHERE cached_prompt_tokens IS NULL) AS cache_unknown,
            avg(decode_tps)                                                 AS decode_tps_avg,
            percentile_cont(0.5)  WITHIN GROUP (ORDER BY ttft_ms)           AS ttft_p50_ms,
            percentile_cont(0.95) WITHIN GROUP (ORDER BY ttft_ms)           AS ttft_p95_ms,
            percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms)       AS duration_p95_ms
        FROM request_logs
        WHERE created_at >= :cutoff
    """
    result = await session.execute(
        text(sql), {"cutoff": _cutoff(window), "errors": list(_ERROR_OUTCOMES)}
    )
    return dict(result.mappings().one())


async def series(session: AsyncSession, window: str, by: str) -> list[dict]:
    """Time-bucketed per-model / per-upstream aggregates.

    Bucket = epoch-floor to the window's width (1m / 5m / 1h). Epoch math on a
    timestamptz is inherently UTC-aligned: identical to date_trunc for 1m/1h and
    extends correctly to the 5m width date_trunc cannot express.
    """
    _lookback, width = WINDOWS[window]
    name_expr = (
        "requested_model" if by == "model" else "COALESCE(upstream_name, '(deleted)')"
    )
    sql = f"""
        SELECT
            to_timestamp(floor(extract(epoch FROM created_at) / :width) * :width) AS bucket,
            {name_expr}                                            AS series_name,
            count(*)                                               AS requests,
            COALESCE(sum(prompt_tokens), 0)                        AS prompt_tokens,
            COALESCE(sum(completion_tokens), 0)                    AS completion_tokens,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY prefill_tps) AS prefill_tps_p50,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY uncached_prefill_tps) AS uncached_prefill_tps_p50,
            avg(prefill_tps) AS prefill_tps_avg,
            avg(uncached_prefill_tps) AS uncached_prefill_tps_avg,
            COALESCE(sum(cached_prompt_tokens), 0) AS cached_prompt_tokens,
            COALESCE(sum(uncached_prompt_tokens), 0) AS uncached_prompt_tokens,
            count(*) FILTER (WHERE cached_prompt_tokens > 0) AS cache_hits,
            count(*) FILTER (WHERE cached_prompt_tokens = 0) AS cache_misses,
            count(*) FILTER (WHERE cached_prompt_tokens IS NULL) AS cache_unknown,
            avg(decode_tps)                                        AS decode_tps_avg,
            percentile_cont(0.95) WITHIN GROUP (ORDER BY ttft_ms) AS ttft_p95_ms
        FROM request_logs
        WHERE created_at >= :cutoff
        GROUP BY bucket, series_name
        ORDER BY bucket, series_name
    """
    result = await session.execute(
        text(sql), {"cutoff": _cutoff(window), "width": width}
    )
    return [dict(r) for r in result.mappings()]


def requests_query(
    *,
    model: str | None,
    upstream_id,
    outcome: str | None,
    endpoint: str | None,
    stream: bool | None,
    modality: str | None,
    cursor: tuple[datetime, object] | None,
    limit: int,
) -> Select:
    """Keyset-paginated (created_at, id) DESC request-log page, as an ORM Select."""
    stmt = select(RequestLog)
    if model is not None:
        stmt = stmt.where(RequestLog.requested_model == model)
    if upstream_id is not None:
        stmt = stmt.where(RequestLog.upstream_id == upstream_id)
    if outcome is not None:
        stmt = stmt.where(RequestLog.outcome == outcome)
    if endpoint is not None:
        stmt = stmt.where(RequestLog.endpoint == endpoint)
    if stream is not None:
        stmt = stmt.where(RequestLog.stream == stream)
    if modality is not None:
        stmt = stmt.where(RequestLog.modality == modality)
    if cursor is not None:
        stmt = stmt.where(
            tuple_(RequestLog.created_at, RequestLog.id) < tuple_(*cursor)
        )
    return stmt.order_by(RequestLog.created_at.desc(), RequestLog.id.desc()).limit(limit)
