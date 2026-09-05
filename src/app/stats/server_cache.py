"""Periodic vLLM cache counter sampling, independent of per-request usage.

Only complete, contiguous, reset-free intervals contribute to window totals.
Counter baselines survive router restarts. The first sample is never a delta.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import math
import re

import httpx
from sqlalchemy import delete, func, select

from ..db import session_scope
from ..models import ServerCacheSample, Upstream
from ..upstreams import get_client
from .queries import WINDOWS

logger = logging.getLogger(__name__)
INTERVAL = 30
MAX_GAP = 90
MAX_BYTES = 2 * 1024 * 1024
_SAMPLE = re.compile(r'^(vllm:prefix_cache_(?:queries|hits)_(?:total|created)|process_start_time_seconds)(\{.*\})?\s+([^\s]+)(?:\s.*)?$')
_LABEL = re.compile(r'\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*("(?:[^"\\]|\\.)*")\s*(?:,|$)')


def source_key(upstream: Upstream) -> str:
    return hashlib.sha256(upstream.base_url.rstrip("/").encode()).hexdigest()


def parse_counters(body: str) -> dict:
    series: dict[str, dict] = {}
    process_start = None
    for line in body.splitlines():
        match = _SAMPLE.match(line)
        if not match:
            continue
        name, raw_labels, raw_value = match.groups()
        value = float(raw_value)
        if not math.isfinite(value) or value < 0:
            raise ValueError("Invalid cache counter")
        if name == "process_start_time_seconds":
            process_start = value
            continue
        labels = {}
        label_text = (raw_labels or "{}")[1:-1]
        position = 0
        while position < len(label_text):
            label = _LABEL.match(label_text, position)
            if label is None or label[1] in labels:
                raise ValueError("Invalid counter labels")
            labels[label[1]] = json.loads(label[2])
            position = label.end()
        key = json.dumps(labels, sort_keys=True)
        metric = name.removeprefix("vllm:prefix_cache_")
        values = series.setdefault(key, {})
        if metric in values:
            raise ValueError("Duplicate cache series")
        values[metric] = value
    for values in series.values():
        q, h = values.get("queries_total"), values.get("hits_total")
        if q is None or h is None or h > q or q != int(q) or h != int(h):
            raise ValueError("Incomplete or invalid cache counters")
        values["process_start"] = process_start
    return series


def counter_delta(previous: dict, current: dict) -> tuple[int, int] | None:
    # Reset/model/engine changes re-baseline the whole server to avoid counting
    # lifetime totals or presenting partial-engine coverage as whole-server data.
    if not previous or previous.keys() != current.keys():
        return None
    queries = hits = 0
    for key, now in current.items():
        before = previous[key]
        for marker in ("queries_created", "hits_created", "process_start"):
            if now.get(marker) != before.get(marker):
                return None
        dq = now["queries_total"] - before["queries_total"]
        dh = now["hits_total"] - before["hits_total"]
        if dq < 0 or dh < 0 or dh > dq:
            return None
        queries += int(dq)
        hits += int(dh)
    return queries, hits


async def scrape(app, upstream: Upstream) -> tuple[str, dict | None]:
    client = await get_client(app, upstream)
    headers = {"authorization": f"Bearer {upstream.api_key}"} if upstream.api_key else {}
    try:
        async with asyncio.timeout(5):
            async with client.stream("GET", "/metrics", headers=headers, timeout=5) as response:
                if response.status_code != 200:
                    return ("unsupported" if response.status_code == 404 else "unavailable"), None
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content.extend(chunk)
                    if len(content) > MAX_BYTES:
                        return "invalid", None
        counters = parse_counters(content.decode("utf-8"))
        return ("ok", counters) if counters else ("unsupported", None)
    except (httpx.HTTPError, TimeoutError):
        return "unavailable", None
    except (ValueError, UnicodeError):
        return "invalid", None


async def record_sample(app, upstream: Upstream, status: str, counters: dict | None, now: datetime) -> None:
    async with session_scope(database_url=app.state.settings.database_url) as session:
        # Serializes concurrent sampler workers; also handles upstream removal or
        # edits during the HTTP request without contaminating the new source.
        current = await session.scalar(select(Upstream).where(Upstream.id == upstream.id).with_for_update())
        if current is None or not current.enabled or source_key(current) != source_key(upstream):
            return
        previous = await session.scalar(select(ServerCacheSample).where(
            ServerCacheSample.upstream_id == upstream.id
        ).order_by(ServerCacheSample.created_at.desc()).limit(1))
        gap = (now - previous.created_at).total_seconds() if previous else None
        if gap is not None and gap < INTERVAL * 0.75:
            return
        sample = ServerCacheSample(upstream_id=upstream.id, source_key=source_key(upstream),
                                   created_at=now, status=status, counters=counters, observed_seconds=0)
        if (status == "ok" and previous is not None and previous.counters
                and previous.source_key == sample.source_key and gap <= MAX_GAP):
            delta = counter_delta(previous.counters, counters)
            if delta is None:
                sample.status = "reset"
            else:
                sample.interval_started_at = previous.created_at
                sample.observed_seconds = gap
                sample.query_tokens, sample.hit_tokens = delta
        session.add(sample)


async def collect_once(app) -> None:
    async with session_scope(database_url=app.state.settings.database_url) as session:
        upstreams = list((await session.scalars(select(Upstream).where(Upstream.enabled))).all())
        await session.execute(delete(ServerCacheSample).where(
            ServerCacheSample.created_at < datetime.now(timezone.utc) - timedelta(days=30, seconds=MAX_GAP)
        ))
    semaphore = asyncio.Semaphore(4)

    async def collect(upstream):
        async with semaphore:
            status, counters = await scrape(app, upstream)
            await record_sample(app, upstream, status, counters, datetime.now(timezone.utc))

    results = await asyncio.gather(*(collect(upstream) for upstream in upstreams), return_exceptions=True)
    for result in results:
        if isinstance(result, Exception):
            logger.warning("Server cache sample failed: %s", type(result).__name__)


async def run_sampler(app) -> None:
    while True:
        try:
            await collect_once(app)
        except Exception:
            logger.exception("Server cache sampling cycle failed")
        await asyncio.sleep(INTERVAL)


async def server_cache_summary(session, window: str) -> list[dict]:
    now = datetime.now(timezone.utc)
    cutoff = now - WINDOWS[window][0]
    result = []
    upstreams = await session.scalars(select(Upstream).where(Upstream.enabled).order_by(Upstream.name))
    for upstream in upstreams:
        identity = (ServerCacheSample.upstream_id == upstream.id,
                    ServerCacheSample.source_key == source_key(upstream))
        latest = await session.scalar(select(ServerCacheSample).where(*identity).order_by(
            ServerCacheSample.created_at.desc()).limit(1))
        totals = (await session.execute(select(
            func.sum(ServerCacheSample.query_tokens).label("queried_tokens"),
            func.sum(ServerCacheSample.hit_tokens).label("hit_tokens"),
            func.coalesce(func.sum(ServerCacheSample.observed_seconds), 0).label("observed_seconds"),
            func.min(ServerCacheSample.interval_started_at).label("observed_from"),
            func.max(ServerCacheSample.created_at).label("observed_to"),
        ).where(*identity, ServerCacheSample.interval_started_at >= cutoff))).mappings().one()
        totals = dict(totals)
        skipped = await session.scalar(select(func.count()).select_from(ServerCacheSample).where(
            *identity, ServerCacheSample.created_at >= cutoff, ServerCacheSample.query_tokens.is_(None)))
        status = latest.status if latest else "collecting"
        if latest and (now - latest.created_at).total_seconds() > MAX_GAP:
            status = "stale"
        elif status == "ok" and totals["queried_tokens"] is None:
            status = "collecting"
        q, h = totals["queried_tokens"], totals["hit_tokens"]
        result.append({"upstream_id": str(upstream.id), "upstream_name": upstream.name,
                       "status": status, "last_sample_at": latest.created_at if latest else None,
                       **totals, "miss_tokens": q - h if q is not None else None,
                       "hit_rate": h / q if q else None, "unmeasured_samples": skipped,
                       "window_seconds": WINDOWS[window][0].total_seconds()})
    return result
