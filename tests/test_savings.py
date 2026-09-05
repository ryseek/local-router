"""Comparison prices are optional metadata; savings use disjoint token counts."""
from datetime import datetime, timedelta, timezone

import pytest
import httpx


PRICES = {
    "input_price_per_million": 2,
    "cached_input_price_per_million": 0.5,
    "output_price_per_million": 8,
}


async def test_prices_roundtrip_clear_validate_and_preserve_on_discovery(
    client, add_upstream, add_model, make_client, make_upstream_transport,
):
    up = await add_upstream()
    model = await add_model(up)
    url = f"/api/models/{model.id}"
    initial = (await client.get("/api/models")).json()[0]
    assert all(initial[field] is None for field in PRICES)
    saved = await client.patch(url, json=PRICES)
    assert saved.status_code == 200
    assert {field: saved.json()[field] for field in PRICES} == PRICES
    nested = (await client.get("/api/upstreams")).json()[0]["models"][0]
    assert {field: nested[field] for field in PRICES} == PRICES

    c, _app = make_client(lambda u: httpx.AsyncClient(
        transport=make_upstream_transport(json_body={"data": [{"id": "model-1"}]}),
        base_url=u.base_url,
    ))
    assert (await c.post(f"/api/upstreams/{up.id}/discover")).json()["ok"]
    row = (await c.get("/api/models")).json()[0]
    assert {field: row[field] for field in PRICES} == PRICES
    for field in PRICES:
        for invalid in (-1, "NaN", "Infinity", 10_000_000_000, 0.000000001, True):
            assert (await client.patch(url, json={field: invalid})).status_code == 422
    assert (await client.patch(url, json={"input_price_per_million": 0.00000001})).json()["input_price_per_million"] == 0.00000001
    cleared = (await client.patch(url, json={"input_price_per_million": None})).json()
    assert cleared["input_price_per_million"] is None
    assert cleared["output_price_per_million"] == 8


async def test_savings_split_cache_match_upstream_and_apply_current_prices(
    client, add_upstream, add_model, add_request_log,
):
    up = await add_upstream()
    other = await add_upstream(name="other")
    model = await add_model(up, **PRICES)
    await add_model(other, input_price_per_million=10, cached_input_price_per_million=1, output_price_per_million=20)
    # Reasoning tokens are part of completion, never billed twice.
    await add_request_log(upstream_id=up.id, prompt_tokens=1_000_000,
                          cached_prompt_tokens=800_000, uncached_prompt_tokens=200_000,
                          completion_tokens=100_000, reasoning_tokens=80_000, token_source="upstream")
    # Same name, different upstream price. Full cache makes regular read zero.
    await add_request_log(upstream_id=other.id, prompt_tokens=1_000_000,
                          cached_prompt_tokens=1_000_000, completion_tokens=100_000,
                          token_source="upstream", endpoint="responses", stream=True)
    # Outside the chosen time window.
    await add_request_log(upstream_id=up.id, prompt_tokens=1_000_000,
                          created_at=datetime.now(timezone.utc) - timedelta(days=2))
    stats = (await client.get("/api/stats/savings?window=24h")).json()
    assert stats["requests"] == stats["priced_requests"] == 2
    assert stats["configured_models"] == 2
    assert stats["currency"] == "USD"
    assert stats["input_tokens"] == 200_000
    assert stats["cached_input_tokens"] == 1_800_000
    assert stats["output_tokens"] == 200_000
    assert stats["input_cost"] == pytest.approx(0.4)
    assert stats["cached_input_cost"] == pytest.approx(1.4)
    assert stats["output_cost"] == pytest.approx(2.8)
    assert stats["total_cost"] == pytest.approx(4.6)
    assert stats["unknown_cache_requests"] == stats["missing_token_requests"] == 0
    await client.patch(f"/api/models/{model.id}", json={"output_price_per_million": 10})
    assert (await client.get("/api/stats/savings")).json()["total_cost"] == pytest.approx(4.8)


async def test_savings_coverage_unknown_cache_and_partial_usage(
    client, add_upstream, add_model, add_request_log,
):
    up = await add_upstream()
    await add_model(up, **PRICES)
    await add_model(up, "partial", input_price_per_million=2)
    await add_request_log(upstream_id=up.id, prompt_tokens=1_000_000,
                          completion_tokens=50_000, token_source="estimated", outcome="cancelled")
    await add_request_log(upstream_id=up.id, prompt_tokens=None,
                          completion_tokens=50_000, outcome="upstream_error")
    await add_request_log(upstream_id=up.id, prompt_tokens=500_000,
                          cached_prompt_tokens=0, completion_tokens=None)
    await add_request_log(upstream_id=up.id, requested_model="partial", prompt_tokens=10_000_000)
    await add_request_log(upstream_id=up.id, requested_model="removed", prompt_tokens=10_000_000)
    await add_request_log(upstream_id=None, prompt_tokens=10_000_000)
    stats = (await client.get("/api/stats/savings?window=1h")).json()
    assert stats["requests"] == 6
    assert stats["priced_requests"] == stats["unpriced_requests"] == 3
    assert stats["unknown_cache_requests"] == 1
    assert stats["missing_token_requests"] == 2
    assert stats["estimated_token_requests"] == 1
    assert stats["input_tokens"] == 1_500_000
    assert stats["cached_input_tokens"] == 0
    assert stats["output_tokens"] == 100_000
    assert stats["total_cost"] == pytest.approx(3.8)


async def test_savings_empty_unconfigured_and_free(client, add_upstream, add_model, add_request_log):
    stats = (await client.get("/api/stats/savings")).json()
    assert stats["total_cost"] == stats["requests"] == stats["configured_models"] == 0
    up = await add_upstream()
    model = await add_model(up)
    await add_request_log(upstream_id=up.id, prompt_tokens=1_000_000, completion_tokens=100_000)
    stats = (await client.get("/api/stats/savings")).json()
    assert stats["configured_models"] == stats["total_cost"] == 0
    assert stats["unpriced_requests"] == 1
    await client.patch(f"/api/models/{model.id}", json={field: 0 for field in PRICES})
    stats = (await client.get("/api/stats/savings")).json()
    assert stats["configured_models"] == stats["priced_requests"] == 1
    assert stats["total_cost"] == 0
    assert (await client.get("/api/stats/savings?window=invalid")).status_code == 422
