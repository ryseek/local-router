"""Live telemetry follows in-flight streams without retaining response content."""
import asyncio
import json

import httpx
import pytest

from app.proxy.live import LiveStreams, OutputHistory
from app.proxy.sse import SseScanner


def test_registry_rates_frozen_completion_retention_and_idempotent_cleanup():
    now = 1.0
    live = LiveStreams(clock=lambda: now)
    key = live.start(model="m", upstream="u", endpoint="chat", t0=now)
    assert live.snapshot()["waiting_count"] == 1
    now = 2.0
    live.update(key, size=80, first_token_at=now, output_events=1)
    now = 4.0
    live.update(key, size=100, first_token_at=2, output_events=5)
    snapshot = live.snapshot()
    assert snapshot["streaming_count"] == 1
    row = snapshot["items"][0]
    assert row["elapsed_ms"] == 3000
    assert row["ttft_ms"] == 1000
    assert row["events_per_second"] == 2
    assert row["response_bytes"] == 180
    now = 6.0
    assert live.snapshot()["items"][0]["idle_ms"] == 2000
    live.finish(key, "ok")
    live.finish(key, "cancelled")
    live.update(key, size=500, first_token_at=2, output_events=99)
    finished = live.snapshot()["recent"][0]
    assert finished["phase"] == "ok"
    assert finished["finished_at_ms"] > 0
    assert finished["history"] == {"unit": "events", "points": [(1000, 1), (3000, 5)]}
    assert live.snapshot()["active_count"] == 0
    now = 8.0
    assert live.snapshot()["recent"][0] == finished
    now = 3600.0
    assert live.snapshot()["recent"] == [finished]


def test_live_snapshot_and_recent_history_are_bounded():
    live = LiveStreams(clock=lambda: 1)
    keys = [live.start(model="m", upstream="u", endpoint="chat", t0=1) for _ in range(60)]
    assert live.snapshot()["active_count"] == 60
    assert len(live.snapshot()["items"]) == 50
    for key in keys:
        live.finish(key, "ok")
    assert [r["id"] for r in live.snapshot()["recent"]] == keys[:-21:-1]


def test_fast_stream_records_output_without_any_polls():
    now = 10.0
    live = LiveStreams(clock=lambda: now)
    key = live.start(model="fast", upstream="u", endpoint="chat", t0=now)
    for now, events, tokens in [(10.01, 0, 0), (10.08, 1, 1), (10.08, 2, 3),
                                (10.25, 3, 42), (10.79, 4, 181), (10.8, 4, 181)]:
        live.update(key, size=1, first_token_at=10.08 if events else None,
                    output_events=events, output_tokens=tokens, has_live_usage=True)
    live.finish(key, "ok")
    now += 60
    row = live.snapshot()["recent"][0]
    assert row["elapsed_ms"] == 800
    assert row["history"] == {"unit": "tokens", "points": [(80, 3), (250, 42), (790, 181)]}


@pytest.mark.parametrize("counts", [(None, 42), (3, 2), (1, 1)])
def test_late_missing_or_corrected_usage_keeps_event_timing(counts):
    history = OutputHistory()
    history.record(10, 1, counts[0], counts[0] is not None)
    history.record(50, 2, counts[1], True)
    history.record(70, 2, 200, True)
    assert history.snapshot() == {"unit": "events", "points": [(10, 1), (50, 2)]}


def test_history_compaction_preserves_timestamps_and_final_count():
    history = OutputHistory()
    for i in range(1, 10001):
        history.record(i * 7, i, 3 * i, True)
        assert len(history.points) <= history.MAX_POINTS
    points = history.snapshot()["points"]
    assert points[-1] == (70000, 30000)
    assert all(ms * 3 == tokens * 7 for ms, tokens in points)
    assert all(a[0] < b[0] for a, b in zip(points, points[1:]))


def test_progress_read_does_not_flush_partial_sse():
    scanner = SseScanner("chat", clock=lambda: 2)
    scanner.feed(b'data: {"choices":[{"delta":{"content":"hel')
    assert scanner.first_token_at is None
    assert scanner.output_events == 0
    scanner.feed(b'lo"}}]}\n\n')
    assert scanner.first_token_at == 2
    assert scanner.output_events == 1
    scanner.feed(b'data: {"choices":[]}\n\ndata: [DONE]\n\n')
    assert scanner.output_events == 1
    assert scanner.metrics().completion_text == "hello"


@pytest.mark.parametrize("adapter", ["chat", "responses"])
async def test_live_api_observes_waiting_streaming_and_completion(adapter, make_client, add_upstream, add_model):
    upstream = await add_upstream()
    await add_model(upstream)
    connected, start_output, generated, finish = (asyncio.Event() for _ in range(4))
    event = {"choices": [{"delta": {"content": "private output"}}]} if adapter == "chat" else {"type": "response.output_text.delta", "delta": "private output"}
    chunk = f"data: {json.dumps(event)}\n\n".encode()

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield chunk
            generated.set()
            await finish.wait()
            yield b"data: [DONE]\n\n"

    async def handler(request):
        connected.set()
        await start_output.wait()
        return httpx.Response(200, stream=Stream(), headers={"content-type": "text/event-stream"})

    client, _ = make_client(client_factory=lambda up: httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=up.base_url))
    body = {"model": "model-1", "stream": True}
    body.update({"messages": [{"role": "user", "content": "private prompt"}]} if adapter == "chat" else {"input": "private prompt"})
    path = "/v1/chat/completions" if adapter == "chat" else "/v1/responses"
    task = asyncio.create_task(client.post(path, json=body))
    try:
        await asyncio.wait_for(connected.wait(), 2)
        before = await client.get("/api/stats/live")
        assert before.headers["cache-control"] == "no-store"
        assert before.json()["waiting_count"] == 1
        start_output.set()
        await asyncio.wait_for(generated.wait(), 2)
        during = (await client.get("/api/stats/live")).json()
        assert during["streaming_count"] == 1
        assert during["items"][0]["output_events"] == 1
        assert during["items"][0]["response_bytes"] == len(chunk)
        assert "private" not in json.dumps(during)
        finish.set()
        response = await asyncio.wait_for(task, 2)
        assert response.content == chunk + b"data: [DONE]\n\n"
        after = (await client.get("/api/stats/live")).json()
        assert after["active_count"] == 0
        assert after["recent"][0]["phase"] == "ok"
    finally:
        start_output.set()
        finish.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_cancel_while_connecting_cleans_live_state(make_client, add_upstream, add_model):
    up = await add_upstream()
    await add_model(up)
    connected = asyncio.Event()

    async def handler(request):
        connected.set()
        await asyncio.Event().wait()

    client, app = make_client(client_factory=lambda up: httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=up.base_url))
    task = asyncio.create_task(client.post("/v1/chat/completions", json={"model": "model-1", "messages": [], "stream": True}))
    await asyncio.wait_for(connected.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    snapshot = app.state.live_streams.snapshot()
    assert snapshot["active_count"] == 0
    assert snapshot["recent"][0]["phase"] == "cancelled"


@pytest.mark.parametrize("kind", ["status", "connection"])
async def test_upstream_errors_clear_live_state(kind, make_client, add_upstream, add_model):
    up = await add_upstream()
    await add_model(up)

    async def handler(request):
        if kind == "connection":
            raise httpx.ConnectError("unreachable")
        return httpx.Response(503, json={"error": "unavailable"})

    client, app = make_client(client_factory=lambda up: httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=up.base_url))
    response = await client.post("/v1/chat/completions", json={"model": "model-1", "messages": [], "stream": True})
    assert response.status_code in (502, 503)
    assert app.state.live_streams.snapshot()["active_count"] == 0
    assert app.state.live_streams.snapshot()["recent"][0]["phase"] == "upstream_error"


async def test_live_registry_is_isolated_per_app(make_client):
    client, app = make_client()
    other, _ = make_client()
    app.state.live_streams.start(model="m", upstream="u", endpoint="chat", t0=0)
    assert (await client.get("/api/stats/live")).json()["active_count"] == 1
    assert (await other.get("/api/stats/live")).json()["active_count"] == 0
