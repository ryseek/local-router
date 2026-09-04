"""POST /v1/responses: same pipeline, Responses-API dialect (input, usage events)."""

import asyncio
import json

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


def _sse(payload):
    body = payload if isinstance(payload, str) else json.dumps(payload)
    return f"data: {body}\n\n".encode()


def _delta(text):
    return _sse({"type": "response.output_text.delta", "item_id": "o1", "delta": text})


COMPLETED = {
    "type": "response.completed",
    "response": {
        "id": "resp-1",
        "usage": {
            "input_tokens": 11,
            "output_tokens": 5,
            "output_tokens_details": {"reasoning_tokens": 2},
        },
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


async def test_responses_stream_usage_and_passthrough(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    chunks = [_delta("Hel"), _delta("lo"), _sse(COMPLETED), _sse("[DONE]")]
    transport = make_upstream_transport(chunks=chunks, delay=0.02)
    client, app = make_client(client_factory=_factory(_slow(transport)))

    resp = await client.post(
        "/v1/responses", json={"model": "model-1", "input": "hi", "stream": True}
    )
    assert resp.status_code == 200
    assert b'"delta": "Hel"' in resp.content
    assert b'"delta": "lo"' in resp.content
    assert b"response.completed" in resp.content
    assert resp.content.rstrip().endswith(b"data: [DONE]")

    req = transport.requests[0]
    assert req.url.path == "/v1/responses"
    sent = json.loads(req.content)
    # Responses streams report usage natively: never inject chat-only keys
    assert "stream_options" not in sent

    row = (await _rows())[0]
    assert row.endpoint == "responses"
    assert row.outcome == "ok"
    assert row.stream is True
    assert row.token_source == "upstream"
    assert (row.prompt_tokens, row.completion_tokens, row.reasoning_tokens) == (11, 5, 2)
    assert row.ttft_ms is not None and row.ttft_ms > 0
    assert row.decode_tps > 0


async def test_responses_nonstream_usage_normalized(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    json_body = {
        "id": "resp-2",
        "object": "response",
        "status": "completed",
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "hi there"}]}
        ],
        "usage": {
            "input_tokens": 9,
            "output_tokens": 4,
            "output_tokens_details": {"reasoning_tokens": 1},
        },
    }
    transport = make_upstream_transport(json_body=json_body)
    client, app = make_client(client_factory=_factory(transport))

    resp = await client.post("/v1/responses", json={"model": "model-1", "input": "yo"})
    assert resp.status_code == 200
    assert resp.json() == json_body  # verbatim passthrough

    row = (await _rows())[0]
    assert row.endpoint == "responses"
    assert row.outcome == "ok"
    assert row.stream is False
    assert row.token_source == "upstream"
    assert (row.prompt_tokens, row.completion_tokens, row.reasoning_tokens) == (9, 4, 1)


async def test_responses_nonstream_no_usage_estimated_from_output(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    json_body = {
        "id": "resp-3",
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": "estimated body"}],
            }
        ],
    }
    transport = make_upstream_transport(json_body=json_body)
    client, app = make_client(client_factory=_factory(transport))
    await client.post("/v1/responses", json={"model": "model-1", "input": "hello there"})

    row = (await _rows())[0]
    assert row.token_source == "estimated"
    assert row.completion_tokens == tokens.estimate_completion("estimated body") > 0
    assert row.prompt_tokens == tokens.estimate_prompt("hello there", is_responses=True) > 0


async def test_missing_input_is_client_error(client):
    resp = await client.post("/v1/responses", json={"model": "model-1"})
    assert resp.status_code == 400
    assert resp.json()["error"]["message"] == "'input' is required"

    row = (await _rows())[0]
    assert row.outcome == "client_error"
    assert row.endpoint == "responses"


async def test_responses_unknown_model_records_router_error(client):
    resp = await client.post("/v1/responses", json={"model": "ghost", "input": "hi"})
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "model_not_found"

    row = (await _rows())[0]
    assert row.outcome == "router_error"
    assert row.endpoint == "responses"
    assert row.upstream_id is None


async def test_responses_image_modality(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    transport = make_upstream_transport()
    client, app = make_client(client_factory=_factory(transport))
    body = {
        "model": "model-1",
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": "describe"},
                    {"type": "input_image", "image_url": "https://x/y.png"},
                ],
            }
        ],
    }
    resp = await client.post("/v1/responses", json=body)
    assert resp.status_code == 200
    row = (await _rows())[0]
    assert row.modality == "image"
    assert row.outcome == "ok"
