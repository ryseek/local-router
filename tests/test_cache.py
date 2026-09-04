"""Cache reporting stays distinct from unknown usage across both proxy dialects."""
import json

import httpx
import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import RequestLog
from app.proxy.metrics import write_request_log
from app.proxy.sse import SseScanner, normalize_usage


@pytest.mark.parametrize("adapter,prompt_key,details_key", [
    ("chat", "prompt_tokens", "prompt_tokens_details"),
    ("responses", "input_tokens", "input_tokens_details"),
])
@pytest.mark.parametrize("value,expected", [(0, 0), (80, 80), (100, 100), (None, None), (-1, None), (101, None), (True, None), (1.5, None), (float("nan"), None), (float("inf"), None), ("80", 80)])
def test_normalize_cache(adapter, prompt_key, details_key, value, expected):
    usage = normalize_usage({prompt_key: 100, details_key: {"cached_tokens": value}}, adapter)
    assert usage["cached_prompt_tokens"] == expected


def test_cache_never_inferred_from_missing_details_or_estimated_prompt():
    assert normalize_usage({"prompt_tokens": 100}, "chat")["cached_prompt_tokens"] is None
    assert normalize_usage({"completion_tokens": 2, "prompt_tokens_details": {"cached_tokens": 10}}, "chat")["cached_prompt_tokens"] is None


@pytest.mark.parametrize("adapter", ["chat", "responses"])
@pytest.mark.parametrize("stream", [False, True])
async def test_cache_survives_proxy_and_request_api(adapter, stream, make_client, add_upstream, add_model, make_upstream_transport):
    up = await add_upstream()
    await add_model(up)
    if adapter == "chat":
        path = "/v1/chat/completions"
        body = {"model": "model-1", "messages": [{"role": "user", "content": "hi"}], "stream": stream}
        usage = {"prompt_tokens": 100, "completion_tokens": 2, "prompt_tokens_details": {"cached_tokens": 80}}
        event = {"choices": [{"delta": {"content": "hi"}}]}
        final = {"choices": [], "usage": usage}
    else:
        path = "/v1/responses"
        body = {"model": "model-1", "input": "hi", "stream": stream}
        usage = {"input_tokens": 100, "output_tokens": 2, "input_tokens_details": {"cached_tokens": 80}}
        event = {"type": "response.output_text.delta", "delta": "hi"}
        final = {"type": "response.completed", "response": {"usage": usage}}
    metadata = {"choices": [{"delta": {"role": "assistant"}}]} if adapter == "chat" else {"type": "response.created"}
    chunks = [b": keepalive\n\n", *(f"data: {json.dumps(e)}\n\n".encode() for e in [metadata, event, final])]
    transport = make_upstream_transport(chunks=chunks if stream else None, json_body={"usage": usage}, delay=0.01)
    client, _ = make_client(client_factory=lambda upstream: httpx.AsyncClient(transport=transport, base_url=upstream.base_url))
    response = await client.post(path, json=body)
    assert response.status_code == 200
    if stream:
        assert response.content == b"".join(chunks)
    else:
        assert response.json() == {"usage": usage}
    row = (await client.get("/api/requests")).json()["items"][0]
    assert row["cached_prompt_tokens"] == 80
    assert row["uncached_prompt_tokens"] == 20
    if stream:
        assert row["ttft_ms"] >= 20  # role/lifecycle event arrives one interval earlier
        assert row["uncached_prefill_tps"] == pytest.approx(20 / (row["ttft_ms"] / 1000))
        assert row["prefill_tps"] == pytest.approx(row["uncached_prefill_tps"] * 5)
    else:
        assert row["uncached_prefill_tps"] is None


@pytest.mark.parametrize("cached,expected", [(None, None), (0, 400), (80, 80), (100, 0), (101, None)])
async def test_cache_adjusted_rates(cached, expected):
    await write_request_log(t0=1, endpoint="chat", requested_model="m", stream=True, outcome="ok", prompt_tokens=100, cached_prompt_tokens=cached, first_data_at=1.25, clock=lambda: 2)
    async with session_scope() as session:
        row = (await session.execute(select(RequestLog))).scalar_one()
    assert row.uncached_prefill_tps == expected
    assert row.prefill_tps == 400


@pytest.mark.parametrize("adapter,metadata,generated", [
    ("chat", {"choices": [{"delta": {"role": "assistant", "content": ""}}]}, {"choices": [{"delta": {"content": "Hi"}}]}),
    ("chat", {"choices": []}, {"choices": [{"delta": {"reasoning_content": "Think"}}]}),
    ("chat", {"choices": []}, {"choices": [{"delta": {"tool_calls": [{"function": {"arguments": "{"}}]}}]}),
    ("responses", {"type": "response.created"}, {"type": "response.output_text.delta", "delta": "Hi"}),
    ("responses", {"type": "response.in_progress"}, {"type": "response.reasoning_summary_text.delta", "delta": "Think"}),
    ("responses", {"type": "response.output_item.added"}, {"type": "response.function_call_arguments.delta", "delta": "{"}),
])
def test_ttft_ignores_metadata_but_includes_reasoning_and_tools(adapter, metadata, generated):
    now = 1.0
    scanner = SseScanner(adapter, clock=lambda: now)
    scanner.feed(f"data: {json.dumps(metadata)}\n\n".encode())
    assert scanner.metrics().first_token_at is None
    now = 5.0
    # Timestamp is captured on the payload line, not a delayed blank separator.
    scanner.feed(f"data: {json.dumps(generated)}\n".encode())
    now = 6.0
    scanner.feed(b"\n")
    assert scanner.metrics().first_token_at == 5.0
    assert scanner.metrics().first_data_at == 1.0


def test_control_only_stream_has_no_token_time():
    scanner = SseScanner("chat")
    scanner.feed(b'data: {broken\n\ndata: {"usage":{"prompt_tokens":100}}\n\ndata: [DONE]\n\n')
    assert scanner.metrics().first_token_at is None


async def test_cache_aggregates_include_unknown_without_counting_as_misses(client, add_request_log):
    await add_request_log(prompt_tokens=100, cached_prompt_tokens=80, uncached_prompt_tokens=20, prefill_tps=400, uncached_prefill_tps=80)
    await add_request_log(prompt_tokens=50, cached_prompt_tokens=0, uncached_prompt_tokens=50, prefill_tps=200, uncached_prefill_tps=200)
    await add_request_log(prompt_tokens=900, prefill_tps=10000)
    s = (await client.get("/api/stats/summary")).json()
    assert (s["cache_hits"], s["cache_misses"], s["cache_unknown"]) == (1, 1, 1)
    assert s["cached_prompt_tokens"] == 80
    assert s["uncached_prompt_tokens"] == 70
    assert s["uncached_prefill_tps_avg"] == 140
    assert s["prefill_tps_avg"] == pytest.approx(10600 / 3)
    for by in ["model", "upstream"]:
        points = (await client.get(f"/api/stats/series?by={by}")).json()
        assert sum(p["cache_hits"] for p in points) == 1
        assert sum(p["cache_misses"] for p in points) == 1
        assert sum(p["cache_unknown"] for p in points) == 1
        assert sum(p["cached_prompt_tokens"] for p in points) == 80
