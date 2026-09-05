"""Exercise incremental ASGI delivery; HTTPX's ASGITransport buffers bodies."""

import asyncio
import json
import zlib
from contextlib import suppress

import httpx
import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import RequestLog


def _sse(payload):
    data = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return f"data: {data}\n\n".encode()


@pytest.mark.parametrize("endpoint", ["chat/completions", "responses"])
@pytest.mark.parametrize("compressed", [False, True], ids=["identity", "gzip"])
async def test_stream_delivers_before_next_upstream_chunk(
    endpoint, compressed, make_client, add_upstream, add_model
):
    up = await add_upstream()
    await add_model(up)
    release = asyncio.Event()
    closed = asyncio.Event()
    requests = []

    if endpoint == "responses":
        body = {"model": "model-1", "input": "hello", "stream": True}
        first = _sse({"type": "response.output_text.delta", "delta": "héllo"})
        last = _sse({
            "type": "response.completed",
            "response": {"usage": {"input_tokens": 3, "output_tokens": 2}},
        })
    else:
        body = {
            "model": "model-1", "messages": [{"role": "user", "content": "hello"}],
            "stream": True,
        }
        first = _sse({"choices": [{"delta": {"content": "héllo"}}]})
        last = _sse({"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}})
    last += _sse("[DONE]")

    class GatedStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            compressor = zlib.compressobj(wbits=31) if compressed else None
            if compressor:
                encoded = compressor.compress(first) + compressor.flush(zlib.Z_SYNC_FLUSH)
                # Include a gzip-header-only read that decodes to no SSE bytes.
                yield encoded[:10]
                yield encoded[10:]
            else:
                yield first
            # The test releases this only AFTER it receives the first SSE event.
            # Any whole-body or fixed-size buffering will deadlock and fail.
            await release.wait()
            yield compressor.compress(last) + compressor.flush() if compressor else last

        async def aclose(self):
            closed.set()

    async def handler(request):
        requests.append(request)
        headers = {"content-type": "text/event-stream"}
        if compressed:
            headers["content-encoding"] = "gzip"
        return httpx.Response(200, headers=headers, stream=GatedStream())

    _, app = make_client(client_factory=lambda upstream: httpx.AsyncClient(
        base_url=upstream.base_url, transport=httpx.MockTransport(handler),
    ))
    path = f"/v1/{endpoint}"
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
        "server": ("test", 80), "client": ("testclient", 50000),
        "headers": [(b"host", b"test"), (b"content-type", b"application/json")],
    }
    sent_request = False
    messages = asyncio.Queue()

    async def receive():
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        await messages.put(message)

    task = asyncio.create_task(app(scope, receive, send))
    received = b""
    try:
        start = await asyncio.wait_for(messages.get(), timeout=5)
        assert start["type"] == "http.response.start"
        assert start["status"] == 200
        headers = dict(start["headers"])
        assert headers[b"x-accel-buffering"] == b"no"
        assert headers[b"cache-control"] == b"no-cache, no-transform"
        assert b"content-length" not in headers
        assert b"content-encoding" not in headers

        while len(received) < len(first):
            message = await asyncio.wait_for(messages.get(), timeout=5)
            assert message["type"] == "http.response.body"
            assert message["more_body"]
            received += message["body"]
        assert received == first
        assert not closed.is_set()
        assert not task.done()
        assert app.state.live_streams.snapshot()["items"][0]["output_events"] == 1
        assert requests[0].headers["accept-encoding"] == "identity"

        release.set()
        await asyncio.wait_for(task, timeout=5)
        while not messages.empty():
            received += messages.get_nowait()["body"]
        assert received == first + last
        assert closed.is_set()
        assert app.state.live_streams.snapshot()["active_count"] == 0
    finally:
        release.set()
        if not task.done():
            task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    async with session_scope() as session:
        row = (await session.execute(select(RequestLog))).scalar_one()
    assert row.outcome == "ok"
    assert row.token_source == "upstream"
    assert (row.prompt_tokens, row.completion_tokens) == (3, 2)
    assert row.ttft_ms is not None
