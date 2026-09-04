"""POST /v1/chat/completions non-streaming: passthrough, recording, error mapping."""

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


def _factory(transport):
    return lambda upstream: httpx.AsyncClient(
        transport=transport, base_url=upstream.base_url
    )


def _failing_factory(exc):
    def factory(upstream):
        return httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: (_ for _ in ()).throw(exc)),
            base_url=upstream.base_url,
        )

    return factory


BODY = {"model": "model-1", "messages": [{"role": "user", "content": "hi"}]}


async def test_ok_passthrough_row_and_forwarded_request(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1", api_key="sk-up")
    await add_model(up, model_id="model-1")
    json_body = {
        "id": "cmpl-1",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "ok"},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 3,
            "completion_tokens": 2,
            "completion_tokens_details": {"reasoning_tokens": 1},
        },
    }
    transport = make_upstream_transport(json_body=json_body)
    client, app = make_client(client_factory=_factory(transport))

    body = {
        **BODY,
        "reasoning_effort": "high",
        "chat_template_kwargs": {"thinking": True},
    }
    resp = await client.post(
        "/v1/chat/completions",
        json=body,
        headers={"user-agent": "probe-agent", "authorization": "Bearer client-secret"},
    )
    assert resp.status_code == 200
    assert resp.json() == json_body  # upstream JSON passes through verbatim
    assert resp.headers["content-type"].startswith("application/json")

    req = transport.requests[0]
    assert req.url.path == "/v1/chat/completions"
    # auth comes from the upstream registration; client's own header is ignored
    assert req.headers["authorization"] == "Bearer sk-up"
    sent = json.loads(req.content)
    assert sent["reasoning_effort"] == "high"
    assert sent["chat_template_kwargs"] == {"thinking": True}
    assert "stream_options" not in sent  # injection only for streams

    rows = await _rows()
    assert len(rows) == 1
    row = rows[0]
    assert row.outcome == "ok"
    assert row.status_code == 200
    assert (row.endpoint, row.requested_model, row.stream) == ("chat", "model-1", False)
    assert row.upstream_id == up.id and row.upstream_name == "u1"
    assert row.token_source == "upstream"
    assert (row.prompt_tokens, row.completion_tokens, row.reasoning_tokens) == (3, 2, 1)
    assert row.ttft_ms is None  # non-stream: rates unobservable
    assert row.prefill_tps is None and row.decode_tps is None
    assert row.duration_ms >= 0
    assert (row.modality, row.reasoning_effort, row.client) == ("text", "high", "probe-agent")
    assert row.error is None


async def test_client_auth_dropped_when_upstream_has_no_key(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")  # no api_key
    await add_model(up, model_id="model-1")
    transport = make_upstream_transport()
    client, app = make_client(client_factory=_factory(transport))
    resp = await client.post(
        "/v1/chat/completions", json=BODY, headers={"authorization": "Bearer x"}
    )
    assert resp.status_code == 200
    assert "authorization" not in transport.requests[0].headers


async def test_upstream_500_passthrough_verbatim(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    err = {"error": {"message": "boom", "type": "server_error"}}
    transport = make_upstream_transport(json_body=err, status=500)
    client, app = make_client(client_factory=_factory(transport))

    resp = await client.post("/v1/chat/completions", json=BODY)
    assert resp.status_code == 500
    assert resp.json() == err

    rows = await _rows()
    assert len(rows) == 1
    row = rows[0]
    assert row.outcome == "upstream_error"
    assert row.status_code == 500
    assert "boom" in row.error
    assert row.token_source == "none"
    assert row.prompt_tokens is None and row.completion_tokens is None


async def test_missing_usage_estimated(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    text = "hello there general kenobi"
    transport = make_upstream_transport(
        json_body={
            "id": "c",
            "choices": [
                {"index": 0, "message": {"role": "assistant", "content": text}}
            ],
        }
    )
    client, app = make_client(client_factory=_factory(transport))
    resp = await client.post("/v1/chat/completions", json=BODY)
    assert resp.status_code == 200

    row = (await _rows())[0]
    assert row.outcome == "ok"
    assert row.token_source == "estimated"
    assert row.prompt_tokens == tokens.estimate_prompt(BODY["messages"]) > 0
    assert row.completion_tokens == tokens.estimate_completion(text) > 0
    assert row.reasoning_tokens is None
    assert row.prefill_tps is None and row.decode_tps is None


async def test_partial_usage_is_mixed(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    transport = make_upstream_transport(
        json_body={
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "estimated tail"},
                }
            ],
            "usage": {"prompt_tokens": 12},
        }
    )
    client, app = make_client(client_factory=_factory(transport))
    await client.post("/v1/chat/completions", json=BODY)

    row = (await _rows())[0]
    assert row.token_source == "mixed"
    assert row.prompt_tokens == 12
    assert row.completion_tokens == tokens.estimate_completion("estimated tail") > 0


async def test_unknown_model_404_model_not_found(client):
    resp = await client.post(
        "/v1/chat/completions",
        json={"model": "ghost", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 404
    err = resp.json()["error"]
    assert err["type"] == "invalid_request_error"
    assert err["code"] == "model_not_found"
    assert "ghost" in err["message"]

    rows = await _rows()
    assert len(rows) == 1
    row = rows[0]
    assert row.outcome == "router_error"
    assert row.status_code == 404
    assert row.upstream_id is None and row.upstream_name is None
    assert row.requested_model == "ghost"
    assert row.token_source == "none"


async def test_bad_json_is_router_error(client):
    resp = await client.post(
        "/v1/chat/completions",
        content=b"{not json",
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["type"] == "invalid_request_error"

    rows = await _rows()
    assert len(rows) == 1
    assert rows[0].outcome == "router_error"
    assert rows[0].status_code == 400
    assert rows[0].requested_model == ""


async def test_missing_messages_is_client_error(client):
    resp = await client.post("/v1/chat/completions", json={"model": "model-1"})
    assert resp.status_code == 400
    assert resp.json()["error"]["message"] == "'messages' is required"

    rows = await _rows()
    assert rows[0].outcome == "client_error"
    assert rows[0].status_code == 400


async def test_missing_model_is_client_error(client):
    resp = await client.post(
        "/v1/chat/completions", json={"messages": [{"role": "user", "content": "x"}]}
    )
    assert resp.status_code == 400
    rows = await _rows()
    assert rows[0].outcome == "client_error"
    assert rows[0].requested_model == ""


async def test_image_modality_detected(
    make_client, add_upstream, add_model, make_upstream_transport
):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    transport = make_upstream_transport()
    client, app = make_client(client_factory=_factory(transport))
    body = {
        "model": "model-1",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "what is this"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
                ],
            }
        ],
    }
    resp = await client.post("/v1/chat/completions", json=body)
    assert resp.status_code == 200
    row = (await _rows())[0]
    assert row.modality == "image"
    assert row.outcome == "ok"


async def test_connect_error_maps_to_502(make_client, add_upstream, add_model):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    client, app = make_client(
        client_factory=_failing_factory(httpx.ConnectError("connection refused"))
    )
    resp = await client.post("/v1/chat/completions", json=BODY)
    assert resp.status_code == 502
    err = resp.json()["error"]
    assert err["type"] == "upstream_error"
    assert err["code"] is None

    row = (await _rows())[0]
    assert row.outcome == "upstream_error"
    assert row.status_code == 502
    assert row.upstream_id == up.id
    assert "connection refused" in row.error


async def test_timeout_maps_to_504(make_client, add_upstream, add_model):
    up = await add_upstream(name="u1")
    await add_model(up, model_id="model-1")
    client, app = make_client(
        client_factory=_failing_factory(httpx.ReadTimeout("read timed out"))
    )
    resp = await client.post("/v1/chat/completions", json=BODY)
    assert resp.status_code == 504
    err = resp.json()["error"]
    assert err["type"] == "timeout"

    row = (await _rows())[0]
    assert row.outcome == "upstream_error"
    assert row.status_code == 504
