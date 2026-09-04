"""resolve: model->upstream selection, round-robin rotation, 404 shape."""

import httpx
import pytest
from sqlalchemy import select

from app.db import session_scope
from app.errors import RouterError
from app.main import create_app
from app.models import RequestLog
from app.resolve import resolve


async def _resolve_once(app, model: str):
    async with session_scope() as session:
        return await resolve(app, session, model)


async def test_unknown_model_raises_model_not_found():
    app = create_app()
    with pytest.raises(RouterError) as exc:
        await _resolve_once(app, "nope")
    err = exc.value
    assert err.status_code == 404
    assert err.code == "model_not_found"
    assert err.err_type == "invalid_request_error"
    assert "nope" in err.message


async def test_disabled_upstream_excluded(add_upstream, add_model):
    up = await add_upstream(name="off", enabled=False)
    await add_model(up, model_id="model-1")
    app = create_app()
    with pytest.raises(RouterError) as exc:
        await _resolve_once(app, "model-1")
    assert exc.value.code == "model_not_found"


async def test_rr_counter_rotates_and_clients_pooled(add_upstream, add_model):
    a = await add_upstream(name="alpha", base_url="http://a")
    b = await add_upstream(name="bravo", base_url="http://b")
    await add_model(a, model_id="model-1")
    await add_model(b, model_id="model-1")

    app = create_app(client_factory=lambda up: httpx.AsyncClient(base_url=up.base_url))
    picks = [(await _resolve_once(app, "model-1"))[0].name for _ in range(5)]
    # candidates ordered by name -> alpha, bravo, alpha, bravo, alpha
    assert picks == ["alpha", "bravo", "alpha", "bravo", "alpha"]
    assert app.state.rr["model-1"] == 5
    # clients built once per upstream and cached on app.state
    assert set(app.state.upstream_clients) == {a.id, b.id}
    for client in app.state.upstream_clients.values():
        await client.aclose()


async def test_round_robin_served_via_http(
    make_client, add_upstream, add_model, make_upstream_transport
):
    a = await add_upstream(name="rr-a", base_url="http://a")
    b = await add_upstream(name="rr-b", base_url="http://b")
    await add_model(a, model_id="model-1")
    await add_model(b, model_id="model-1")

    transport = make_upstream_transport(
        json_body={"id": "x", "choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
    )

    def factory(upstream):
        return httpx.AsyncClient(transport=transport, base_url=upstream.base_url)

    client, app = make_client(client_factory=factory)
    body = {"model": "model-1", "messages": [{"role": "user", "content": "hi"}]}
    for _ in range(4):
        resp = await client.post("/v1/chat/completions", json=body)
        assert resp.status_code == 200

    async with session_scope() as s:
        rows = (
            (
                await s.execute(
                    select(RequestLog).order_by(RequestLog.created_at, RequestLog.id)
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 4
    assert [r.outcome for r in rows] == ["ok"] * 4
    assert [r.upstream_name for r in rows] == ["rr-a", "rr-b", "rr-a", "rr-b"]
    assert [r.upstream_id for r in rows] == [a.id, b.id, a.id, b.id]
