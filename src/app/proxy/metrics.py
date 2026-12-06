"""Prefill/decode rate computation + the RequestLog writer.

The writer always uses its own `session_scope` (the proxy records on paths
where no request session exists, including cancelled streams) and shields
the DB write from outer cancellation so disconnect recording actually lands.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Callable

import anyio

from ..db import session_scope
from ..models import RequestLog

logger = logging.getLogger("app.proxy.metrics")

ERROR_TEXT_LIMIT = 2000
CLIENT_LIMIT = 200

# A completion delivered faster than this is a buffering artifact, not decode
# throughput: some upstreams (e.g. TensorFold's playout buffer, speculative
# drafting) flush the whole response at once, so duration - ttft collapses to
# a few ms and the raw formula reports thousands of tok/s. 2000 tok/s is far
# above the fastest measured decode (~450-1100 tok/s per request on the fast
# upstreams, incl. multi-hundred-token responses streamed over hundreds of ms)
# and far below any burst, so legitimate rows survive and bursts are dropped.
MAX_DECODE_TPS = 2000.0


def compute_rates(
    stream: bool,
    ttft_ms: int | None,
    duration_ms: int,
    prompt_tokens: int | None,
    completion_tokens: int | None,
) -> tuple[float | None, float | None]:
    """(prefill_tps, decode_tps) — only observable on a stream with ttft > 0.

    Effective prefill includes cached tokens. Cache-adjusted prefill is recorded
    separately when cache usage is known. The first output token is already
    included in TTFT: decode = (completion_tokens - 1) / (duration - ttft)_seconds.
    A one-token response has no observable decode interval. Non-stream rows
    keep both NULL. Stream completion includes transport/cleanup overhead.
    """
    if not stream or not ttft_ms or ttft_ms <= 0:
        return None, None
    prefill = (
        prompt_tokens / (ttft_ms / 1000.0)
        if prompt_tokens and prompt_tokens > 0
        else None
    )
    decode = None
    decode_s = (duration_ms - ttft_ms) / 1000.0
    if completion_tokens and completion_tokens > 1 and decode_s > 0:
        rate = (completion_tokens - 1) / decode_s
        if rate <= MAX_DECODE_TPS:
            decode = rate
    return prefill, decode


async def write_request_log(
    *,
    t0: float,
    endpoint: str,
    requested_model: str,
    stream: bool,
    outcome: str,
    upstream_id: uuid.UUID | None = None,
    upstream_name: str | None = None,
    status_code: int | None = None,
    error: str | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    cached_prompt_tokens: int | None = None,
    reasoning_tokens: int | None = None,
    token_source: str = "none",
    first_data_at: float | None = None,
    modality: str = "text",
    reasoning_effort: str | None = None,
    client: str | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Insert one request_logs row; never raises, never breaks the client response."""
    now = clock()
    ttft_ms: int | None = None
    if stream and first_data_at is not None:
        ttft_ms = max(0, int(round((first_data_at - t0) * 1000)))
    duration_ms = max(0, int(round((now - t0) * 1000)))
    prefill_tps, decode_tps = compute_rates(
        stream, ttft_ms, duration_ms, prompt_tokens, completion_tokens
    )
    if (prompt_tokens is None or cached_prompt_tokens is None
            or not 0 <= cached_prompt_tokens <= prompt_tokens):
        cached_prompt_tokens = None
    uncached = prompt_tokens - cached_prompt_tokens if cached_prompt_tokens is not None else None
    uncached_prefill = (
        uncached / (ttft_ms / 1000.0)
        if stream and ttft_ms and ttft_ms > 0 and uncached is not None else None
    )
    cols: dict[str, Any] = {
        "endpoint": endpoint,
        "requested_model": requested_model,
        "upstream_id": upstream_id,
        "upstream_name": upstream_name,
        "stream": stream,
        "outcome": outcome,
        "status_code": status_code,
        "error": error[:ERROR_TEXT_LIMIT] if error else None,
        "prompt_tokens": prompt_tokens,
        "cached_prompt_tokens": cached_prompt_tokens,
        "uncached_prompt_tokens": uncached,
        "uncached_prefill_tps": uncached_prefill,
        "completion_tokens": completion_tokens,
        "reasoning_tokens": reasoning_tokens,
        "token_source": token_source,
        "ttft_ms": ttft_ms,
        "duration_ms": duration_ms,
        "prefill_tps": prefill_tps,
        "decode_tps": decode_tps,
        "modality": modality,
        "reasoning_effort": reasoning_effort,
        "client": client[:CLIENT_LIMIT] if client else None,
    }
    try:
        with anyio.CancelScope(shield=True):
            async with session_scope() as session:
                session.add(RequestLog(**cols))
    except Exception:
        logger.exception(
            "request-log write failed (endpoint=%s model=%s outcome=%s)",
            endpoint,
            requested_model,
            outcome,
        )
