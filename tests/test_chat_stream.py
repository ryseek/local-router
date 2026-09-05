"""POST /v1/chat/completions streaming: verbatim pump, usage capture, SSE adapter."""

import asyncio
import json

import httpx
import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import RequestLog
from app.proxy import tokens
from app.proxy.sse import SseScanner


async def _rows():
    async with session_scope() as s:
        res = await s.execute(
            select(RequestLog).order_by(RequestLog.created_at, RequestLog.id)
        )
        return list(res.scalars().all())


def _sse(payload):
    body = payload if isinstance(payload, str) else json.dumps(payload)
    return f"data: {body}\n\n".encode()


def _delta(text):
    return _sse({"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]})


USAGE_CHUNK = {
    "choices": [],
    "usage": {
        "prompt_tokens": 11,
        "completion_tokens": 5,
        "completion_tokens_details": {"reasoning_tokens": 2},
    },
}


def _slow(inner, delay=0.012):
    """Wrap a transport so the first upstream byte lands >= `delay` after proxy start."""

    async def handler(request):
        await asyncio.sleep(delay)
        return await inner.handler(request)

    return httpx.MockTransport(handler)


def _factory(transport):
    return lambda upstream: httpx.AsyncClient(
        transport=transport, base_url=upstream.base_url
    )


BODY = {"model": "model-1", "messages": [{"role": "user", "content": "hi"}], "stream": True}


async def test_stream_happy_path_passthrough_and_metrics(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    chunks = [_delta("Hel"), _delta("lo"), _sse(USAGE_CHUNK), _sse("[DONE]")]
    transport = make_upstream_transport(chunks=chunks, delay=0.02)
    client, app = make_client(client_factory=_factory(_slow(transport)))

    resp = await client.post("/v1/chat/completions", json=BODY)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    # every upstream byte reaches the client verbatim, usage chunk included
    assert b'"content": "Hel"' in resp.content
    assert b'"content": "lo"' in resp.content
    assert b'"prompt_tokens": 11' in resp.content
    assert resp.content.rstrip().endswith(b"data: [DONE]")

    row = (await _rows())[0]
    assert row.outcome == "ok"
    assert row.stream is True
    assert row.token_source == "upstream"
    assert (row.prompt_tokens, row.completion_tokens, row.reasoning_tokens) == (11, 5, 2)
    assert row.ttft_ms is not None and row.ttft_ms > 0
    assert row.prefill_tps == pytest.approx(row.prompt_tokens / (row.ttft_ms / 1000))
    assert row.decode_tps > 0
    assert row.decode_tps == pytest.approx(
        (row.completion_tokens - 1) / ((row.duration_ms - row.ttft_ms) / 1000)
    )
    assert row.error is None


async def test_stream_options_injected_when_absent(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    transport = make_upstream_transport(chunks=[_sse("[DONE]")])
    client, app = make_client(client_factory=_factory(transport))
    await client.post("/v1/chat/completions", json=BODY)

    sent = json.loads(transport.requests[0].content)
    assert sent["stream_options"] == {"include_usage": True}
    assert sent["stream"] is True


async def test_client_stream_options_never_overridden(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    transport = make_upstream_transport(chunks=[_sse("[DONE]")])
    client, app = make_client(client_factory=_factory(transport))
    body = {**BODY, "stream_options": {"include_usage": False}}
    await client.post("/v1/chat/completions", json=body)

    sent = json.loads(transport.requests[0].content)
    assert sent["stream_options"] == {"include_usage": False}


async def test_stream_without_usage_estimated(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    chunks = [_delta("Hello"), _delta(" there"), _sse("[DONE]")]
    transport = make_upstream_transport(chunks=chunks, delay=0.02)
    client, app = make_client(client_factory=_factory(_slow(transport)))
    await client.post("/v1/chat/completions", json=BODY)

    row = (await _rows())[0]
    assert row.outcome == "ok"
    assert row.token_source == "estimated"
    assert row.completion_tokens == tokens.estimate_completion("Hello there") > 0
    assert row.prompt_tokens == tokens.estimate_prompt(BODY["messages"]) > 0
    assert row.reasoning_tokens is None
    assert row.ttft_ms is not None and row.ttft_ms > 0
    assert row.decode_tps > 0


async def test_stream_upstream_error_json_passthrough(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    err = {"error": {"message": "nope", "type": "server_error"}}
    transport = make_upstream_transport(json_body=err, status=500)
    client, app = make_client(client_factory=_factory(transport))

    resp = await client.post("/v1/chat/completions", json=BODY)
    assert resp.status_code == 500  # stream request, upstream answered JSON 500
    assert resp.json() == err
    assert resp.headers["content-type"].startswith("application/json")

    row = (await _rows())[0]
    assert row.outcome == "upstream_error"
    assert row.status_code == 500
    assert "nope" in row.error
    assert row.token_source == "none"
    assert row.ttft_ms is None


def test_scanner_chunk_boundaries_keepalive_and_unparseable():
    ticks = iter(["t1", "t2"])
    scanner = SseScanner("chat", clock=lambda: next(ticks))
    scanner.feed(b": openai-stream keepalive\n\n")
    assert scanner.metrics().first_data_at is None  # comments never mark TTFT

    scanner.feed(b'data: {"choices":[{"index":0,"delta":{"con')
    scanner.feed(b'tent":"h\xc3\xa9llo"}}]}\n')  # event still open; multibyte split
    scanner.feed(b"\ndata: {broken json\n\n")  # closes prev, second event unparseable

    metrics = scanner.metrics()
    assert metrics.first_data_at == "t1"  # line-shape observation on first data line
    assert metrics.completion_text == "héllo"  # boundary-safe text survives
    assert metrics.usage is None
    # metrics() is idempotent
    assert scanner.metrics() == metrics


def test_scanner_flushes_unterminated_tail_event():
    scanner = SseScanner("responses")
    scanner.feed(b'data: {"type":"response.output_text.delta","delta":"tail"}')
    metrics = scanner.metrics()
    assert metrics.completion_text == "tail"
    assert metrics.first_data_at is not None
    assert metrics.usage is None
