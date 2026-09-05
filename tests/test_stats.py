"""Stats API: summary aggregates, series buckets, keyset-paginated request log."""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta, timezone

import pytest


def floor_bucket(ts: datetime, width_s: int) -> datetime:
    """Mirror of the SQL: to_timestamp(floor(epoch/w)*w) -> UTC-aligned bucket."""
    return datetime.fromtimestamp(
        math.floor(ts.timestamp() / width_s) * width_s, tz=timezone.utc
    )


def minute_base(ago: timedelta) -> datetime:
    """Whole-minute timestamp safely in the past — deterministic bucket math."""
    return (datetime.now(timezone.utc) - ago).replace(second=0, microsecond=0)


# ------------------------------------------------------------------ summary


async def test_summary_exact_aggregates(client, add_request_log):
    when = datetime.now(timezone.utc) - timedelta(hours=2)  # in 24h/7d, out of 1h
    # 9 rows: ttft 100..900 step 100; decode 10/20/30 on the first three;
    # outcomes: 6 ok, 1 cancelled, 1 upstream_error, 1 router_error.
    for i in range(1, 10):
        kw: dict = dict(created_at=when, ttft_ms=i * 100, duration_ms=100)
        kw["outcome"] = {2: "cancelled", 3: "upstream_error", 4: "router_error"}.get(
            i, "ok"
        )
        if i <= 3:
            kw["decode_tps"] = i * 10.0
        if i == 1:
            kw.update(prompt_tokens=10, completion_tokens=7, reasoning_tokens=2)
        elif i == 3:
            kw.update(prompt_tokens=5, completion_tokens=3)
        await add_request_log(**kw)
    # outside the 24h window but inside 7d
    await add_request_log(created_at=datetime.now(timezone.utc) - timedelta(hours=25))

    s = (await client.get("/api/stats/summary")).json()  # default 24h
    assert s["requests"] == 9
    assert s["ok"] == 6
    assert s["errors"] == 2  # upstream_error + router_error
    assert s["cancelled"] == 1
    assert s["prompt_tokens"] == 15  # NULL rows treated as 0
    assert s["completion_tokens"] == 10
    assert s["reasoning_tokens"] == 2
    assert s["decode_tps_avg"] == 20.0  # (10+20+30)/3, NULLs ignored
    # percentile_cont over 100..900: p50 = 5th value exactly; p95 = 0.95 between 8th/9th
    assert s["ttft_p50_ms"] == 500.0
    assert s["ttft_p95_ms"] == pytest.approx(860.0)
    assert s["duration_p95_ms"] == 100.0

    s7 = (await client.get("/api/stats/summary?window=7d")).json()
    assert s7["requests"] == 10  # 25h-old row now included

    s1 = (await client.get("/api/stats/summary?window=1h")).json()
    assert s1 == {
        "requests": 0,
        "ok": 0,
        "errors": 0,
        "cancelled": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "reasoning_tokens": 0,
        "prefill_tps_p50": None,
        "uncached_prefill_tps_p50": None,
        "prefill_tps_avg": None,
        "uncached_prefill_tps_avg": None,
        "cached_prompt_tokens": 0,
        "uncached_prompt_tokens": 0,
        "cache_hits": 0,
        "cache_misses": 0,
        "cache_unknown": 0,
        "decode_tps_avg": None,  # aggregates over empty windows are NULL -> null
        "ttft_p50_ms": None,
        "ttft_p95_ms": None,
        "duration_p95_ms": None,
    }


async def test_summary_rejects_bad_window(client):
    assert (await client.get("/api/stats/summary?window=15m")).status_code == 422


# ------------------------------------------------------------------ series


async def test_series_by_model_1m_buckets(client, add_request_log):
    base = minute_base(timedelta(minutes=30))
    rows = [
        # (created_at, model, prompt, ttft, decode)
        (base - timedelta(minutes=4) + timedelta(seconds=5), "m1", 1, 100, None),
        (base - timedelta(minutes=4) + timedelta(seconds=40), "m1", 2, 200, None),
        (base - timedelta(minutes=8) + timedelta(seconds=5), "m1", 3, None, 10.0),
        (base - timedelta(minutes=4) + timedelta(seconds=10), "m2", 4, None, None),
    ]
    for created_at, model, prompt, ttft, decode in rows:
        await add_request_log(
            created_at=created_at,
            requested_model=model,
            prompt_tokens=prompt,
            ttft_ms=ttft,
            decode_tps=decode,
            duration_ms=100,
        )

    points = (await client.get("/api/stats/series?window=1h&by=model")).json()
    for p in points:
        p["bucket"] = datetime.fromisoformat(p["bucket"])
        assert p.pop("cache_unknown") == p["requests"]
        for key in ("cache_hits", "cache_misses", "cached_prompt_tokens", "uncached_prompt_tokens"):
            assert p.pop(key) == 0
        assert p.pop("prefill_tps_p50") is None
        assert p.pop("uncached_prefill_tps_p50") is None
        assert p.pop("prefill_tps_avg") is None
        assert p.pop("uncached_prefill_tps_avg") is None
    assert points == [
        {
            "bucket": base - timedelta(minutes=8),
            "series_name": "m1",
            "requests": 1,
            "prompt_tokens": 3,
            "completion_tokens": 0,
            "decode_tps_avg": 10.0,
            "ttft_p95_ms": None,
        },
        {
            "bucket": base - timedelta(minutes=4),
            "series_name": "m1",
            "requests": 2,
            "prompt_tokens": 3,
            "completion_tokens": 0,
            "decode_tps_avg": None,
            "ttft_p95_ms": pytest.approx(195.0),  # p95 of [100, 200]
        },
        {
            "bucket": base - timedelta(minutes=4),
            "series_name": "m2",
            "requests": 1,
            "prompt_tokens": 4,
            "completion_tokens": 0,
            "decode_tps_avg": None,
            "ttft_p95_ms": None,
        },
    ]


async def test_series_by_upstream_5m_buckets(client, add_request_log):
    # Two timestamps straddling the next 5-minute boundary, deterministically.
    base = minute_base(timedelta(hours=6))
    edge = floor_bucket(base, 300) + timedelta(seconds=300)
    t_a, t_b = edge - timedelta(seconds=1), edge + timedelta(seconds=1)
    await add_request_log(created_at=t_a, upstream_name="alpha", duration_ms=50)
    await add_request_log(created_at=t_b, upstream_name="alpha", duration_ms=50)
    await add_request_log(
        created_at=t_a, upstream_id=None, upstream_name=None, duration_ms=50
    )

    points = (await client.get("/api/stats/series?window=24h&by=upstream")).json()
    got = {
        (datetime.fromisoformat(p["bucket"]), p["series_name"], p["requests"])
        for p in points
    }
    # within-bucket series ordering follows the DB collation -> compare as a set
    assert got == {
        (floor_bucket(t_a, 300), "(deleted)", 1),
        (floor_bucket(t_a, 300), "alpha", 1),
        (floor_bucket(t_b, 300), "alpha", 1),
    }
    assert floor_bucket(t_a, 300) != floor_bucket(t_b, 300)  # buckets differ


async def test_series_rejects_bad_params(client):
    assert (await client.get("/api/stats/series?by=garbage")).status_code == 422
    assert (await client.get("/api/stats/series?window=5x")).status_code == 422


# ------------------------------------------------------------------ /api/requests


async def test_requests_keyset_pagination(client, add_request_log):
    base = datetime.now(timezone.utc) - timedelta(minutes=10)
    logs = [
        await add_request_log(created_at=base + timedelta(minutes=i)) for i in range(5)
    ]
    ids = {str(x.id) for x in logs}

    p1 = (await client.get("/api/requests?limit=2")).json()
    assert [x["id"] for x in p1["items"]] == [str(logs[4].id), str(logs[3].id)]
    assert p1["next_cursor"]

    p2 = (await client.get(f"/api/requests?limit=2&cursor={p1['next_cursor']}")).json()
    page2_ids = [x["id"] for x in p2["items"]]
    assert set(page2_ids).isdisjoint({x["id"] for x in p1["items"]})
    assert p2["next_cursor"]

    p3 = (await client.get(f"/api/requests?limit=2&cursor={p2['next_cursor']}")).json()
    assert p3["next_cursor"] is None
    seen = [x["id"] for x in p1["items"] + p2["items"] + p3["items"]]
    assert set(seen) == ids and len(seen) == 5

    # strict (created_at, id) DESC across pages
    def key(item):
        return (datetime.fromisoformat(item["created_at"]), uuid.UUID(item["id"]))

    all_items = p1["items"] + p2["items"] + p3["items"]
    assert all(key(a) > key(b) for a, b in zip(all_items, all_items[1:]))


async def test_requests_tiebreak_same_timestamp_no_overlap(client, add_request_log):
    same = datetime.now(timezone.utc) - timedelta(minutes=5)
    logs = [await add_request_log(created_at=same) for _ in range(3)]

    seen: list[str] = []
    cursor = None
    for _ in range(4):  # 3 single-item pages + one empty page
        url = "/api/requests?limit=1" + (f"&cursor={cursor}" if cursor else "")
        page = (await client.get(url)).json()
        seen += [x["id"] for x in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sorted(seen) == sorted(str(x.id) for x in logs)


async def test_requests_filters(client, add_request_log, add_upstream):
    up = await add_upstream(name="filter-up")
    await add_request_log(
        requested_model="alpha",
        stream=True,
        upstream_id=up.id,
        upstream_name="filter-up",
    )
    await add_request_log(
        requested_model="beta",
        stream=False,
        endpoint="responses",
        outcome="upstream_error",
        modality="image",
    )
    await add_request_log(
        requested_model="alpha", stream=False, outcome="cancelled", reasoning_effort="high"
    )

    r = (await client.get("/api/requests?model=alpha")).json()
    assert len(r["items"]) == 2
    r = (await client.get("/api/requests?model=alpha&outcome=cancelled")).json()
    assert len(r["items"]) == 1
    r = (await client.get("/api/requests?stream=true")).json()
    assert len(r["items"]) == 1 and all(x["stream"] for x in r["items"])
    r = (await client.get(f"/api/requests?upstream_id={up.id}")).json()
    assert len(r["items"]) == 1
    assert r["items"][0]["upstream_name"] == "filter-up"
    r = (await client.get("/api/requests?endpoint=responses&modality=image")).json()
    assert len(r["items"]) == 1
    item = r["items"][0]
    assert item["outcome"] == "upstream_error" and item["endpoint"] == "responses"
    # filter on an unknown model: empty page, no cursor
    r = (await client.get("/api/requests?model=nope")).json()
    assert r == {"items": [], "next_cursor": None}


async def test_request_detail_and_validation(client, add_request_log):
    log = await add_request_log(
        ttft_ms=42,
        decode_tps=12.5,
        error="boom",
        token_source="estimated",
        client="claude-code/1.2 (curl)",
    )
    r = await client.get(f"/api/requests/{log.id}")
    assert r.status_code == 200
    item = r.json()
    assert item["id"] == str(log.id)
    assert item["ttft_ms"] == 42
    assert item["decode_tps"] == 12.5
    assert item["error"] == "boom"
    assert item["token_source"] == "estimated"
    assert item["client"] == "claude-code/1.2 (curl)"  # User-Agent snapshot column
    datetime.fromisoformat(item["created_at"])  # ISO serializable

    assert (await client.get(f"/api/requests/{uuid.uuid4()}")).status_code == 404
    assert (await client.get("/api/requests/not-a-uuid")).status_code == 422
    assert (await client.get("/api/requests?cursor=garbage")).status_code == 400
    assert (await client.get("/api/requests?limit=0")).status_code == 422
    assert (await client.get("/api/requests?limit=501")).status_code == 422  # cap 500


async def test_cursor_pages_stay_bounded_when_new_requests_arrive(client, add_request_log):
    timestamp = datetime.now(timezone.utc) - timedelta(minutes=1)
    logs = [await add_request_log(created_at=timestamp, requested_model="paged") for _ in range(7)]
    await add_request_log(requested_model="other")
    first = (await client.get("/api/requests", params={"model": "paged", "limit": 3})).json()
    new = await add_request_log(requested_model="paged")
    seen = [row["id"] for row in first["items"]]
    cursor = first["next_cursor"]
    sizes = [len(first["items"])]
    while cursor:
        page = (await client.get("/api/requests", params={"model": "paged", "limit": 3, "cursor": cursor})).json()
        sizes.append(len(page["items"]))
        seen.extend(row["id"] for row in page["items"])
        cursor = page["next_cursor"]
    assert sizes == [3, 3, 1]
    assert len(set(seen)) == 7
    assert set(seen) == {str(row.id) for row in logs}
    latest = (await client.get("/api/requests", params={"model": "paged", "limit": 3})).json()
    assert latest["items"][0]["id"] == str(new.id)
