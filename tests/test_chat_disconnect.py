"""Stream interruption: client disconnect -> 'cancelled', mid-stream failure -> 'upstream_error'.

httpx's ASGITransport runs the app to completion before handing back a
response (it cannot propagate a mid-stream disconnect), so the disconnect
harness drives the ASGI app directly in a task and cancels it — exactly what
uvicorn does on a real client gone away. Production recording stays
generator-`finally` based; nothing is weakened for the test.
"""

import asyncio
import json
import time

import httpx
import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import RequestLog
from app.proxy import tokens


async def _rows():
    async with session_scope() as s:
        res = await s.execute(
            select(RequestLog).order_by(RequestLog.created_at, RequestLog.id)
        )
        return list(res.scalars().all())


async def _wait_row(outcome, timeout=2.0):
    deadline = time.monotonic() + timeout
    while True:
        rows = [r for r in await _rows() if r.outcome == outcome]
        if rows:
            return rows[0]
        if time.monotonic() > deadline:
            seen = [r.outcome for r in await _rows()]
            raise AssertionError(f"no {outcome!r} row within {timeout}s; saw {seen}")
        await asyncio.sleep(0.02)


def _sse(text):
    return (
        b'data: {"choices":[{"index":0,"delta":{"content":"'
        + text.encode()
        + b'"}}]}\n\n'
    )


def _scope():
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "query_string": b"",
        "root_path": "",
        "server": ("test", 80),
        "client": ("testclient", 50000),
        "headers": [
            (b"host", b"test"),
            (b"content-type", b"application/json"),
            (b"user-agent", b"disconnect-probe"),
        ],
    }


async def _drive_then_cancel(app, body, *, require_data, until: bytes | None = None):
    """Run the ASGI app; once the desired response body message is observed,
    cancel the task (client-gone semantics) and let it settle."""
    payload = json.dumps(body).encode()
    queue: asyncio.Queue = asyncio.Queue()
    request_complete = False

    async def receive():
        nonlocal request_complete
        if not request_complete:
            request_complete = True
            return {"type": "http.request", "body": payload, "more_body": False}
        # never disconnect on its own — the harness cancels the task
        await asyncio.sleep(30)
        return {"type": "http.disconnect"}

    async def send(message):
        await queue.put(message)

    task = asyncio.create_task(app(_scope(), receive, send))
    try:
        while True:
            msg = await asyncio.wait_for(queue.get(), timeout=5)
            if msg["type"] != "http.response.body" or not msg.get("body"):
                continue
            if until is not None:
                if until in msg["body"]:
                    break
            elif not require_data or b"data:" in msg["body"]:
                break
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        if not task.done():
            task.cancel()


BODY = {"model": "model-1", "messages": [{"role": "user", "content": "hi"}], "stream": True}


async def test_disconnect_after_first_data_records_cancelled(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    # generous inter-chunk delay so the second event can never arrive first
    chunks = [_sse("Aaa bbb ccc"), _sse("Ddd eee fff"), _sse("[DONE]")]
    transport = make_upstream_transport(chunks=chunks, delay=0.05)
    client, app = make_client(
        client_factory=lambda up_: httpx.AsyncClient(
            transport=transport, base_url=up_.base_url
        )
    )

    await _drive_then_cancel(app, BODY, require_data=True)

    row = await _wait_row("cancelled")
    assert app.state.live_streams.snapshot()["active_count"] == 0
    assert app.state.live_streams.snapshot()["recent"][0]["phase"] == "cancelled"
    assert row.stream is True
    assert row.endpoint == "chat"
    assert row.requested_model == "model-1"
    assert row.upstream_id == up.id and row.upstream_name == "u1"
    assert row.duration_ms > 0
    assert row.ttft_ms is not None  # one data event was seen before the cut
    # only the first event's text was observed -> estimate of the partial text
    assert row.token_source == "estimated"
    assert row.completion_tokens == tokens.estimate_completion("Aaa bbb ccc") > 0
    assert row.client == "disconnect-probe"


async def test_disconnect_before_any_data_records_cancelled_without_ttft(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    # first body message is a keepalive comment only: no data event yet
    chunks = [b": ping\n\n", _sse("late content"), _sse("[DONE]")]
    transport = make_upstream_transport(chunks=chunks, delay=0.05)
    client, app = make_client(
        client_factory=lambda up_: httpx.AsyncClient(
            transport=transport, base_url=up_.base_url
        )
    )

    await _drive_then_cancel(app, BODY, require_data=False)

    row = await _wait_row("cancelled")
    assert app.state.live_streams.snapshot()["active_count"] == 0
    assert app.state.live_streams.snapshot()["recent"][0]["phase"] == "cancelled"
    assert row.ttft_ms is None
    assert row.prefill_tps is None and row.decode_tps is None
    assert row.token_source == "estimated"
    assert row.completion_tokens == 0
    assert row.prompt_tokens == tokens.estimate_prompt(BODY["messages"]) > 0


async def test_mid_stream_upstream_failure_records_upstream_error(
    make_client, add_upstream, add_model
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")

    class _Flaky(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield _sse("partial words")
            raise httpx.ReadError("kaboom")

    async def handler(request):
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=_Flaky(),
        )

    def factory(upstream):
        return httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url=upstream.base_url
        )

    client, app = make_client(client_factory=factory)
    # the failure is honest: it surfaces to the client as a broken response...
    with pytest.raises(httpx.ReadError):
        await client.post("/v1/chat/completions", json=BODY)

    # ...and the router still recorded the request
    row = await _wait_row("upstream_error")
    assert app.state.live_streams.snapshot()["active_count"] == 0
    assert app.state.live_streams.snapshot()["recent"][0]["phase"] == "upstream_error"
    assert row.stream is True
    assert "ReadError" in row.error
    assert "kaboom" in row.error
    assert row.token_source == "estimated"
    assert row.completion_tokens == tokens.estimate_completion("partial words") > 0
    assert row.ttft_ms is not None
    assert row.upstream_id == up.id


async def test_disconnect_after_finish_reason_records_ok(
    make_client, add_upstream, add_model, make_upstream_transport
):
    """Agents cut the connection right after the final frame instead of
    draining the usage/[DONE] tail: the response was complete, so the row is
    'ok', not 'cancelled'."""
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    finish = b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"tool_calls"}]}\n\n'
    # generous inter-chunk delay so the cancel lands before the usage tail
    chunks = [_sse("Aaa bbb ccc"), finish, _sse("Ddd"), _sse("[DONE]")]
    transport = make_upstream_transport(chunks=chunks, delay=0.05)
    client, app = make_client(
        client_factory=lambda up_: httpx.AsyncClient(
            transport=transport, base_url=up_.base_url
        )
    )

    await _drive_then_cancel(app, BODY, require_data=False, until=b"finish_reason")

    row = await _wait_row("ok")
    assert app.state.live_streams.snapshot()["active_count"] == 0
    assert app.state.live_streams.snapshot()["recent"][0]["phase"] == "ok"
    assert row.stream is True
    # the abort beat the usage frame -> full text estimated, no upstream counts
    assert row.token_source == "estimated"
    assert row.completion_tokens == tokens.estimate_completion("Aaa bbb ccc") > 0
    assert row.ttft_ms is not None
    assert row.upstream_id == up.id and row.upstream_name == "u1"
