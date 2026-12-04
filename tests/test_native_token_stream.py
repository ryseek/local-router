"""Native exact-token-stream opt-in: option injection, scanner anchors, live rates."""
import asyncio
import json

import httpx
import pytest

from app.proxy.sse import SseScanner


def sse(payload):
    return f"data: {json.dumps(payload)}\n\n".encode()


def anchored_chunk(text, count):
    return {"choices": [{"index": 0, "delta": {"content": text}}],
            "tensorfold_stream": {"version": 1, "token_count": count, "token_id": 42}}


def final_usage(count):
    return {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": count}}


DONE = b"data: [DONE]\n\n"
JSON_REPLY = {"id": "cmpl-fake", "object": "chat.completion",
              "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                           "finish_reason": "stop"}],
              "usage": {"prompt_tokens": 3, "completion_tokens": 2}}


def _capturing_client(make_client, captured, stream_chunks=None):
    async def handler(request):
        captured.append(json.loads(request.content))
        if stream_chunks is not None:
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  content=b"".join(stream_chunks))
        return httpx.Response(200, json=JSON_REPLY)

    client, _ = make_client(client_factory=lambda up: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url=up.base_url))
    return client


# -- scanner -----------------------------------------------------------------


def test_anchor_sets_live_token_count_beside_semantic_deltas():
    scanner = SseScanner("chat", clock=lambda: 1)
    scanner.feed(sse(anchored_chunk("tok", 5)))
    assert scanner.output_tokens == 5
    assert scanner.has_live_usage is True
    scanner.feed(sse(anchored_chunk("tok", 9)))
    assert scanner.output_tokens == 9
    # Events and first-token time come from the deltas, not the anchors.
    assert scanner.output_events == 2
    assert scanner.first_token_at == 1


def test_anchor_on_chunks_without_generated_output_marks_nothing():
    scanner = SseScanner("chat", clock=lambda: 1)
    scanner.feed(sse({"choices": [{"index": 0, "delta": {"role": "assistant"}}],
                      "tensorfold_stream": {"version": 1, "token_count": 3, "token_id": 9}}))
    assert scanner.output_tokens == 3
    assert scanner.has_live_usage is True
    assert scanner.output_events == 0
    assert scanner.first_token_at is None


@pytest.mark.parametrize("bad", [None, True, False, -1, 1.5, "17", [], {}])
def test_malformed_anchor_never_sets_a_live_count(bad):
    scanner = SseScanner("chat")
    scanner.feed(sse({"choices": [{"delta": {"content": "x"}}],
                      "tensorfold_stream": {"version": 1, "token_count": bad}}))
    assert scanner.output_tokens is None
    assert scanner.has_live_usage is False


def test_usage_records_stay_authoritative_over_anchors():
    scanner = SseScanner("chat")
    scanner.feed(sse(anchored_chunk("tok", 5)))
    scanner.feed(sse({**anchored_chunk("tok", 7),
                      "usage": {"prompt_tokens": 10, "completion_tokens": 9}}))
    assert scanner.output_tokens == 9
    scanner.feed(sse(final_usage(12)))
    assert scanner.output_tokens == 12
    assert scanner.metrics().usage["completion_tokens"] == 12


def test_raw_token_chunk_frames_do_not_feed_the_live_count():
    scanner = SseScanner("chat")
    scanner.feed(sse({"object": "tensorfold.token.chunk", "version": 1,
                      "offset": 0, "token_ids": [42, 43]}))
    assert scanner.output_tokens is None
    assert scanner.has_live_usage is False


# -- option injection ---------------------------------------------------------


@pytest.mark.parametrize("flagged,client_options,expected", [
    (True, None, {"include_usage": True, "tensorfold_token_stream_version": 1}),
    (False, None, {"include_usage": True}),
    (True, {"include_usage": True}, {"include_usage": True, "tensorfold_token_stream_version": 1}),
    (True, {"tensorfold_token_stream_version": 1}, {"tensorfold_token_stream_version": 1}),
    (False, {"temperature": 0}, {"temperature": 0}),
])
async def test_stream_options_injection(make_client, add_upstream, add_model,
                                        flagged, client_options, expected):
    up = await add_upstream(native_token_stream=flagged)
    await add_model(up)
    captured: list = []
    client = _capturing_client(make_client, captured, stream_chunks=[DONE])
    body = {"model": "model-1", "stream": True, "messages": [{"role": "user", "content": "hi"}]}
    if client_options is not None:
        body["stream_options"] = client_options
    response = await client.post("/v1/chat/completions", json=body)
    assert response.status_code == 200
    assert captured[0].get("stream_options") == expected


async def test_nonstream_requests_are_never_injected(make_client, add_upstream, add_model):
    up = await add_upstream(native_token_stream=True)
    await add_model(up)
    captured: list = []
    client = _capturing_client(make_client, captured)
    body = {"model": "model-1", "stream": False, "messages": [{"role": "user", "content": "hi"}]}
    response = await client.post("/v1/chat/completions", json=body)
    assert response.status_code == 200
    assert "stream_options" not in captured[0]


async def test_responses_streams_are_never_injected(make_client, add_upstream, add_model):
    up = await add_upstream(native_token_stream=True)
    await add_model(up)
    captured: list = []
    chunks = [sse({"type": "response.completed",
                   "response": {"usage": {"input_tokens": 10, "output_tokens": 4}}}), DONE]
    client = _capturing_client(make_client, captured, stream_chunks=chunks)
    body = {"model": "model-1", "stream": True, "input": "hi"}
    response = await client.post("/v1/responses", json=body)
    assert response.status_code == 200
    assert "stream_options" not in captured[0]


# -- live view -----------------------------------------------------------------


async def test_live_view_reports_tokens_per_second_from_anchors(
    make_client, add_upstream, add_model,
):
    up = await add_upstream(native_token_stream=True)
    await add_model(up)
    generated, finish = asyncio.Event(), asyncio.Event()

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield sse(anchored_chunk("one", 5))
            generated.set()
            await finish.wait()
            yield sse(anchored_chunk("two", 11))
            yield sse(final_usage(23))
            yield DONE

    async def handler(request):
        assert json.loads(request.content)["stream_options"] == {
            "include_usage": True, "tensorfold_token_stream_version": 1}
        return httpx.Response(200, stream=Stream(),
                              headers={"content-type": "text/event-stream"})

    client, _ = make_client(client_factory=lambda up: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url=up.base_url))
    body = {"model": "model-1", "stream": True, "messages": [{"role": "user", "content": "hi"}]}
    task = asyncio.create_task(client.post("/v1/chat/completions", json=body))
    try:
        await asyncio.wait_for(generated.wait(), 2)
        await asyncio.sleep(0.05)
        during = (await client.get("/api/stats/live")).json()
        row = during["items"][0]
        assert row["phase"] == "streaming"
        assert row["output_tokens"] == 5
        assert row["tokens_per_second"] is not None
        finish.set()
        response = await asyncio.wait_for(task, 2)
        assert response.status_code == 200
        await asyncio.sleep(0.05)
        after = (await client.get("/api/stats/live")).json()
        recent = after["recent"][0]
        assert after["active_count"] == 0
        assert recent["phase"] == "ok"
        assert recent["output_tokens"] == 23  # final usage is authoritative
        assert recent["tokens_per_second"] is not None
    finally:
        finish.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


# -- admin API -----------------------------------------------------------------


async def test_admin_crud_for_native_token_stream(client):
    created = await client.post("/api/upstreams", json={
        "name": "tf-box", "base_url": "http://tf.example", "native_token_stream": True})
    assert created.status_code == 201
    assert created.json()["native_token_stream"] is True
    up_id = created.json()["id"]

    plain = await client.post("/api/upstreams", json={
        "name": "plain-box", "base_url": "http://plain.example"})
    assert plain.status_code == 201
    assert plain.json()["native_token_stream"] is False

    patched = await client.patch(f"/api/upstreams/{up_id}",
                                 json={"native_token_stream": False})
    assert patched.status_code == 200
    assert patched.json()["native_token_stream"] is False

    rejected = await client.patch(f"/api/upstreams/{up_id}",
                                  json={"native_token_stream": None})
    assert rejected.status_code == 422