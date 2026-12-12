"""Reported token counts stay separate from output events and local estimates."""
import asyncio
import json

import httpx
import pytest

from app.proxy.live import LiveStreams
from app.proxy.sse import SseScanner


def sse(payload):
    return f"data: {json.dumps(payload)}\n\n".encode()


def chat_usage(count, index=0, text="output"):
    return {"choices": [{"index": index, "delta": {"content": text}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": count}}


def test_usage_observation_waits_for_whole_event_and_does_not_count_chunks_as_tokens():
    scanner = SseScanner("chat", clock=lambda: 2)
    assert scanner.output_tokens is None
    scanner.feed(sse(chat_usage(0, text="")))
    assert scanner.output_tokens == 0
    assert scanner.first_token_at is None
    data = sse(chat_usage(17))
    scanner.feed(data[:-1])
    assert scanner.output_tokens == 0  # reading must not flush the open event
    assert scanner.output_events == 0
    scanner.feed(data[-1:])
    assert scanner.output_tokens == 17
    assert scanner.output_events == 1
    scanner.feed(sse({"choices": [{"delta": {"content": "tail"}}], "usage": None}))
    assert scanner.output_tokens == 17  # no new report is not zero
    scanner.feed(sse({"choices": [], "usage": {"completion_tokens": 21}}))
    assert scanner.output_tokens == 21
    assert scanner.output_events == 2


@pytest.mark.parametrize("bad", [None, True, False, -1, 1.5, "17", [], {}])
def test_malformed_usage_cannot_replace_a_reported_live_count(bad):
    scanner = SseScanner("chat")
    scanner.feed(sse(chat_usage(17)))
    scanner.feed(sse(chat_usage(bad)))
    assert scanner.output_tokens == 17


def test_interleaved_choices_use_cumulative_totals_and_final_usage_is_authoritative():
    scanner = SseScanner("chat")
    for index, count, total in [(0, 4, 4), (1, 7, 11), (0, 6, 13), (1, 7, 13)]:
        scanner.feed(sse(chat_usage(count, index)))
        assert scanner.output_tokens == total
    assert scanner.metrics().usage["completion_tokens"] == 13
    # An upstream can correct its total. Do not clamp it to a fabricated max.
    scanner.feed(sse({"choices": [], "usage": {"completion_tokens": 12}}))
    assert scanner.output_tokens == 12
    assert scanner.metrics().usage["completion_tokens"] == 12


def test_response_final_usage_in_unterminated_tail_and_reasoning_are_not_double_counted():
    scanner = SseScanner("responses")
    scanner.feed(sse({"type": "response.reasoning_text.delta", "delta": "thinking"}))
    scanner.feed(sse({"type": "response.output_text.delta", "delta": "answer"}))
    assert scanner.output_tokens is None
    scanner.feed(sse({"type": "response.completed", "response": {"usage": {
        "input_tokens": 10, "output_tokens": 30, "output_tokens_details": {"reasoning_tokens": 20},
    }}}).rstrip())
    assert scanner.output_tokens is None
    metrics = scanner.metrics()
    assert scanner.output_tokens == 30
    assert metrics.usage["reasoning_tokens"] == 20
    assert scanner.output_events == 2


def test_live_counts_and_rates_are_per_request_and_freeze_on_cancellation():
    now = 1
    live = LiveStreams(clock=lambda: now)
    first = live.start(model="m", upstream="u", endpoint="chat", t0=now)
    second = live.start(model="m", upstream="u", endpoint="chat", t0=now)
    assert live.snapshot()["items"][0]["output_tokens"] is None
    now = 2
    live.update(first, size=1, first_token_at=2, output_events=1, output_tokens=1)
    live.update(second, size=1, first_token_at=2, output_events=1, output_tokens=0)
    assert live.snapshot()["items"][1]["output_tokens"] == 0
    assert live.snapshot()["items"][1]["tokens_per_second"] is None
    now = 4
    live.update(first, size=1, first_token_at=2, output_events=2, output_tokens=41)
    snapshot = live.snapshot()
    assert snapshot["items"][0]["tokens_per_second"] == 20
    assert snapshot["items"][0]["events_per_second"] == .5
    assert snapshot["items"][1]["output_tokens"] == 0
    now = 5
    # A metadata-only final report must not reset output-idle timing.
    live.update(first, size=1, first_token_at=2, output_events=2, output_tokens=43)
    assert live.snapshot()["items"][0]["idle_ms"] == 1000
    live.finish(first, "cancelled")
    finished = live.snapshot()["recent"][0]
    assert finished["output_tokens"] == 43
    assert finished["tokens_per_second"] == 14
    now = 9
    assert live.snapshot()["recent"][0] == finished


def test_total_speed_counts_one_second_including_completed_and_hidden_rows():
    now = 10.0
    live = LiveStreams(clock=lambda: now)
    keys = [live.start(model="m", upstream="u", endpoint="chat", t0=now) for _ in range(60)]
    for key in keys:
        live.update(key, size=1, first_token_at=None, output_events=0, output_tokens=0, has_live_usage=True)
    assert live.snapshot()["token_speed_status"] == "warming"
    now = 10.2
    for key in keys:
        live.update(key, size=1, first_token_at=10.2, output_events=1, output_tokens=5, has_live_usage=True)
    # Updates are cumulative, and duplicate reports contribute nothing.
    now = 10.5
    live.update(keys[0], size=1, first_token_at=10.2, output_events=2, output_tokens=8, has_live_usage=True)
    live.update(keys[0], size=1, first_token_at=10.2, output_events=2, output_tokens=8, has_live_usage=True)
    for key in keys[:30]:
        live.finish(key, "ok")  # more than the bounded recent list retains
    now = 11.05
    snapshot = live.snapshot()
    assert snapshot["active_count"] == 30
    assert snapshot["total_tokens_per_second"] == 303
    assert snapshot["token_speed_status"] == "ready"
    # Multiple viewers and polling cadence do not consume or recompute a rate.
    now = 11.6
    assert live.snapshot()["total_tokens_per_second"] == 303
    now = 12.1
    assert live.snapshot()["total_tokens_per_second"] == 0


def test_final_only_and_late_initial_usage_do_not_create_fake_speed_spikes():
    now = 10.0
    live = LiveStreams(clock=lambda: now)
    final_only = live.start(model="m", upstream="u", endpoint="chat", t0=now)
    now = 10.2
    live.update(final_only, size=1, first_token_at=10.2, output_events=1)
    now = 12.3
    live.update(final_only, size=1, first_token_at=10.2, output_events=1, output_tokens=500)
    live.finish(final_only, "ok")
    assert live.snapshot()["total_tokens_per_second"] is None
    assert live.snapshot()["token_speed_status"] == "unavailable"
    now = 13.1
    assert live.snapshot()["total_tokens_per_second"] is None
    now = 14.1
    assert live.snapshot()["total_tokens_per_second"] == 0
    late = live.start(model="m", upstream="u", endpoint="chat", t0=now)
    live.update(late, size=1, first_token_at=now, output_events=1)
    now = 16.2
    live.update(late, size=1, first_token_at=14.1, output_events=2, output_tokens=1000, has_live_usage=True)
    assert live.snapshot()["token_speed_status"] == "unavailable"  # second 15 has no baseline
    now = 17.2
    live.update(late, size=1, first_token_at=14.1, output_events=3, output_tokens=1012, has_live_usage=True)
    now = 18.1
    assert live.snapshot()["total_tokens_per_second"] == 12


def test_counter_corrections_mark_the_interval_unavailable_and_samples_are_bounded():
    now = 0.0
    live = LiveStreams(clock=lambda: now)
    key = live.start(model="m", upstream="u", endpoint="chat", t0=now)
    live.update(key, size=1, first_token_at=None, output_events=0, output_tokens=0, has_live_usage=True)
    now = .2
    live.update(key, size=1, first_token_at=.2, output_events=1, output_tokens=9, has_live_usage=True)
    now = .4
    live.update(key, size=1, first_token_at=.2, output_events=1, output_tokens=8, has_live_usage=True)
    now = 1.1
    assert live.snapshot()["token_speed_status"] == "unavailable"
    for second in range(2, 100):
        now = second + .1
        live.update(key, size=1, first_token_at=.2, output_events=second, output_tokens=second * 10, has_live_usage=True)
    assert len(live._token_seconds) <= 3
    assert len(live._unmeasured_seconds) <= 3


@pytest.mark.parametrize("mode", ["continuous", "final", "missing", "responses", "cancelled"])
async def test_live_api_receives_real_usage_without_changing_stream_bytes(
    mode, make_client, add_upstream, add_model,
):
    up = await add_upstream()
    await add_model(up)
    generated, finish = asyncio.Event(), asyncio.Event()
    is_responses = mode == "responses"
    first = sse({"type": "response.output_text.delta", "delta": "private output"}) if is_responses else sse(
        chat_usage(17, text="private output") if mode in {"continuous", "cancelled"}
        else {"choices": [{"delta": {"content": "private output"}}]},
    )
    last = sse({"type": "response.completed", "response": {"usage": {"input_tokens": 10, "output_tokens": 23}}}) if is_responses else sse(
        {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 23}},
    )

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield first
            generated.set()
            await finish.wait()
            if mode != "missing":
                yield last
            yield b"data: [DONE]\n\n"

    async def handler(request):
        body = json.loads(request.content)
        if not is_responses:
            assert body["stream_options"] == {"include_usage": True, "continuous_usage_stats": True}
        return httpx.Response(200, stream=Stream(), headers={"content-type": "text/event-stream"})

    client, _ = make_client(client_factory=lambda up: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url=up.base_url,
    ))
    body = {"model": "model-1", "stream": True}
    if is_responses:
        body["input"] = "private prompt"
    else:
        body.update(messages=[{"role": "user", "content": "private prompt"}],
                    stream_options={"include_usage": True, "continuous_usage_stats": True})
    task = asyncio.create_task(client.post("/v1/responses" if is_responses else "/v1/chat/completions", json=body))
    try:
        await asyncio.wait_for(generated.wait(), 2)
        during = (await client.get("/api/stats/live")).json()
        assert during["items"][0]["output_events"] == 1
        assert during["items"][0]["output_tokens"] == (17 if mode in {"continuous", "cancelled"} else None)
        trace = during["items"][0]["history"]
        assert trace["unit"] == ("tokens" if mode in {"continuous", "cancelled"} else "events")
        assert trace["points"][-1][1] == (17 if trace["unit"] == "tokens" else 1)
        assert "private" not in json.dumps(during)
        if mode == "cancelled":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            finish.set()
            response = await asyncio.wait_for(task, 2)
            assert response.content == first + (last if mode != "missing" else b"") + b"data: [DONE]\n\n"
        after = (await client.get("/api/stats/live")).json()
        row = after["recent"][0]
        assert after["active_count"] == 0
        assert row["phase"] == ("cancelled" if mode == "cancelled" else "ok")
        assert row["output_tokens"] == (None if mode == "missing" else 17 if mode == "cancelled" else 23)
        # A final usage-only total must not appear as a burst at the end.
        assert row["history"]["unit"] == ("tokens" if mode == "cancelled" else "events")
        assert row["history"]["points"][-1][1] == (17 if mode == "cancelled" else 1)
        assert "private" not in json.dumps(after)
    finally:
        finish.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
