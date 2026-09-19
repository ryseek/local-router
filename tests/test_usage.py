"""Usage dashboard endpoints: lifetime overview, daily heatmap, by model/upstream/errors."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest


async def _seed(add_upstream, add_model, add_request_log):
    up = await add_upstream(name="ctrl-1", base_url="http://x")
    await add_model(up, "glm")
    await add_model(up, "deepseek")

    now = datetime.now(timezone.utc)
    today = now - timedelta(minutes=5)
    yesterday = now - timedelta(days=1, minutes=5)

    # glm: 2 rows today (1.000.000 prompt / 5.000 completion, cache hit on one),
    # prefill samples 100/300 -> p50 200; decode 100 tps on both big rows.
    await add_request_log(
        created_at=today,
        requested_model="glm",
        upstream_id=up.id,
        upstream_name=up.name,
        prompt_tokens=900_000,
        completion_tokens=4_000,
        cached_prompt_tokens=500_000,
        uncached_prefill_tps=100.0,
        decode_tps=100.0,
        ttft_ms=100,
        duration_ms=100,
        client="cli-a",
    )
    await add_request_log(
        created_at=today,
        requested_model="glm",
        upstream_id=up.id,
        upstream_name=up.name,
        prompt_tokens=100_000,
        completion_tokens=1_000,
        cached_prompt_tokens=0,
        uncached_prefill_tps=300.0,
        decode_tps=100.0,
        ttft_ms=200,
        duration_ms=200,
        client="cli-a",
    )
    # deepseek: one row yesterday, 100 prompt / 50 completion, one upstream error.
    await add_request_log(
        created_at=yesterday,
        requested_model="deepseek",
        upstream_id=up.id,
        upstream_name=up.name,
        prompt_tokens=100,
        completion_tokens=50,
        outcome="upstream_error",
        ttft_ms=300,
        duration_ms=400,
        client="cli-b",
    )
    # old row outside the past-year heatmap window; upstream deleted (NULL), cancelled.
    await add_request_log(
        created_at=now - timedelta(days=400),
        requested_model="glm",
        prompt_tokens=7,
        completion_tokens=3,
        outcome="cancelled",
    )
    return now


async def test_usage_endpoints(client, add_upstream, add_model, add_request_log):
    await _seed(add_upstream, add_model, add_request_log)

    o = (await client.get("/api/stats/usage/overview")).json()
    assert o["requests"] == 4
    assert o["ok"] == 2
    assert o["errors"] == 1
    assert o["cancelled"] == 1
    assert o["prompt_tokens"] == 1_000_107
    assert o["completion_tokens"] == 5_053
    # sessions: (cli-a, today), (cli-b, ~yesterday), (unknown, 400d ago)
    assert o["sessions"] == 3
    assert o["cached_prompt_tokens"] == 500_000
    assert o["cache_hits"] == 1
    assert o["cache_misses"] == 1  # the cached-0 row; NULL usage rows are 'unknown'
    assert o["cache_unknown"] == 2
    # weighted by output tokens: (100*4000 + 100*1000) / 5000; NULL decodes skipped
    assert o["decode_tps_weighted"] == 100.0
    # percentile_cont(0.95) over durations [100, 100, 200, 400]
    assert o["duration_p95_ms"] == pytest.approx(370.0)

    days = (await client.get("/api/stats/usage/daily")).json()
    assert [d["requests"] for d in days] == [1, 2]  # ~yesterday, now; 400d ago excluded
    assert days[0]["errors"] == 1
    assert days[0]["tokens"] == 150
    assert days[-1]["prompt_tokens"] == 1_000_000
    assert days[-1]["completion_tokens"] == 5_000
    assert days[-1]["tokens"] == 1_005_000

    # the lookback parameter bounds the window (the ~yesterday row sits just outside)
    days1 = (await client.get("/api/stats/usage/daily?days=1")).json()
    assert [d["requests"] for d in days1] == [2]

    models = (await client.get("/api/stats/usage/models")).json()
    assert [m["model"] for m in models] == ["glm", "deepseek"]  # token-desc
    assert models[0]["requests"] == 3
    assert models[0]["prompt_tokens"] == 1_000_007
    assert models[0]["completion_tokens"] == 5_003
    assert models[0]["cached_prompt_tokens"] == 500_000
    assert models[0]["cache_hits"] == 1
    assert models[0]["cache_misses"] == 1
    assert models[0]["prefill_tps_p50"] == 200.0
    assert models[0]["decode_tps_weighted"] == 100.0
    assert models[0]["errors"] == 0
    assert models[1]["requests"] == 1
    assert models[1]["errors"] == 1
    assert models[1]["prefill_tps_p50"] is None

    upstreams = (await client.get("/api/stats/usage/upstreams")).json()
    assert [(u["upstream"], u["requests"]) for u in upstreams] == [
        ("ctrl-1", 3),
        ("(deleted)", 1),
    ]
    assert upstreams[0]["prompt_tokens"] == 1_000_100
    assert upstreams[0]["completion_tokens"] == 5_050
    assert upstreams[0]["errors"] == 1
    # percentile_cont(0.95) over ctrl durations [100, 200, 400]: 200 + 0.9*200
    assert upstreams[0]["duration_p95_ms"] == pytest.approx(380.0)
    assert upstreams[0]["decode_tps_weighted"] == 100.0
    assert upstreams[1]["decode_tps_weighted"] is None

    errs = (await client.get("/api/stats/usage/errors")).json()
    assert [(e["outcome"], e["model"], e["requests"]) for e in errs] == [
        ("cancelled", "glm", 1),
        ("upstream_error", "deepseek", 1),
    ]
    assert "last_at" in errs[0]


async def test_usage_empty(client):
    o = (await client.get("/api/stats/usage/overview")).json()
    assert o["requests"] == 0
    assert o["sessions"] == 0
    assert o["decode_tps_weighted"] is None
    assert o["duration_p95_ms"] is None
    assert (await client.get("/api/stats/usage/daily")).json() == []
    assert (await client.get("/api/stats/usage/models")).json() == []
    assert (await client.get("/api/stats/usage/upstreams")).json() == []
    assert (await client.get("/api/stats/usage/errors")).json() == []
