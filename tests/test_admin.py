"""Admin API: upstream CRUD, discover, health, model catalog capabilities."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import httpx

from app.upstreams import get_client

 

INVALID_HOST = "http://router-admin-test.invalid"


async def _by_name(client) -> dict:
    resp = await client.get("/api/upstreams")
    assert resp.status_code == 200
    return {u["name"]: u for u in resp.json()}


# ------------------------------------------------------------------ CRUD


async def test_create_list_patch_delete(client):
    resp = await client.post(
        "/api/upstreams",
        json={"name": "demo", "base_url": "http://svc:8080///", "api_key": "sk-1"},
    )
    assert resp.status_code == 201
    created = resp.json()
    assert created["base_url"] == "http://svc:8080"  # trailing slashes stripped
    assert created["has_api_key"] is True
    assert created["enabled"] is True
    assert created["models"] == []
    up_id = created["id"]

    listing = (await client.get("/api/upstreams")).json()
    assert [u["id"] for u in listing] == [up_id]

    patched = await client.patch(
        f"/api/upstreams/{up_id}", json={"enabled": False, "name": "demo2"}
    )
    assert patched.status_code == 200
    assert patched.json()["enabled"] is False
    assert patched.json()["name"] == "demo2"

    # explicit null clears the key
    cleared = await client.patch(f"/api/upstreams/{up_id}", json={"api_key": None})
    assert cleared.json()["has_api_key"] is False

    deleted = await client.delete(f"/api/upstreams/{up_id}")
    assert deleted.status_code == 204
    assert (await client.get("/api/upstreams")).json() == []


async def test_create_requires_http_scheme(client):
    for bad in ("ftp://example.org", "not a url", "http://", ""):
        resp = await client.post(
            "/api/upstreams", json={"name": f"u-{abs(hash(bad))}", "base_url": bad}
        )
        assert resp.status_code == 422, bad


async def test_create_duplicate_name_409(client):
    body = {"name": "dup", "base_url": "http://a"}
    assert (await client.post("/api/upstreams", json=body)).status_code == 201
    assert (await client.post("/api/upstreams", json=body)).status_code == 409


async def test_api_key_never_serialized(client, add_upstream):
    await add_upstream(name="secretive", api_key="super-secret-value")
    resp = await client.get("/api/upstreams")
    assert "super-secret-value" not in resp.text
    u = (await _by_name(client))["secretive"]
    assert u["has_api_key"] is True
    assert "api_key" not in u


async def test_list_includes_nested_models(client, add_model, add_upstream):
    up = await add_upstream(name="multi")
    await add_model(up, "model-b", supports_vision=True, context_length=4096)
    await add_model(up, "model-a", reasoning_levels=["high"])

    models = (await _by_name(client))["multi"]["models"]
    assert [m["model_id"] for m in models] == ["model-a", "model-b"]  # ordered
    by_id = {m["model_id"]: m for m in models}
    assert by_id["model-b"]["supports_vision"] is True
    assert by_id["model-b"]["context_length"] == 4096
    assert by_id["model-a"]["reasoning_levels"] == ["high"]


async def test_upstream_endpoints_404_for_unknown(client):
    missing = str(uuid.uuid4())
    assert (await client.patch(f"/api/upstreams/{missing}", json={"enabled": False})).status_code == 404
    assert (await client.delete(f"/api/upstreams/{missing}")).status_code == 404
    assert (await client.post(f"/api/upstreams/{missing}/health")).status_code == 404
    assert (await client.post(f"/api/upstreams/{missing}/discover")).status_code == 404


async def test_patch_pooled_client_dropped_on_connection_change(
    make_client, add_upstream, make_upstream_transport
):
    transport = make_upstream_transport()
    c, app = make_client(
        lambda up: httpx.AsyncClient(transport=transport, base_url=up.base_url)
    )
    up = await add_upstream()

    old = await get_client(app, up)
    assert app.state.upstream_clients[up.id] is old

    r = await c.patch(f"/api/upstreams/{up.id}", json={"base_url": "http://other-host"})
    assert r.status_code == 200
    assert up.id not in app.state.upstream_clients  # dropped (and closed)

    new = await get_client(app, up)  # rebuilt lazily
    assert new is not old
    await c.patch(f"/api/upstreams/{up.id}", json={"api_key": "sk-2"})
    assert up.id not in app.state.upstream_clients  # api_key change drops too

    kept = await get_client(app, up)
    r = await c.patch(f"/api/upstreams/{up.id}", json={"name": "renamed"})
    assert r.status_code == 200
    assert app.state.upstream_clients.get(up.id) is kept  # unrelated patch keeps pool


async def test_delete_cascades_models_keeps_log_snapshot(
    client, add_model, add_request_log, add_upstream
):
    up = await add_upstream(name="gone", base_url="http://gone-host")
    await add_model(up, "doomed-model")
    log = await add_request_log(upstream_id=up.id, upstream_name="gone")

    assert (await client.delete(f"/api/upstreams/{up.id}")).status_code == 204

    assert (await client.get("/api/models")).json() == []  # models cascaded
    rows = (await client.get("/api/requests?limit=10")).json()["items"]
    assert len(rows) == 1
    assert rows[0]["id"] == str(log.id)
    assert rows[0]["upstream_id"] is None  # FK SET NULL
    assert rows[0]["upstream_name"] == "gone"  # snapshot kept


# ------------------------------------------------------------------ health / discover


async def test_health_ok_with_bearer(make_client, add_upstream, make_upstream_transport):
    transport = make_upstream_transport(json_body={"object": "list", "data": []})
    c, _app = make_client(
        lambda up: httpx.AsyncClient(transport=transport, base_url=up.base_url)
    )
    up = await add_upstream(api_key="sk-9")

    resp = await c.post(f"/api/upstreams/{up.id}/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert isinstance(body["latency_ms"], int) and body["latency_ms"] >= 0
    req = transport.requests[-1]
    assert req.url.path == "/v1/models"
    assert req.headers["authorization"] == "Bearer sk-9"


async def test_health_connection_error_is_not_5xx(client, add_upstream):
    up = await add_upstream(name="dead", base_url=INVALID_HOST)
    resp = await client.post(f"/api/upstreams/{up.id}/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]


async def test_discover_adds_refreshes_and_preserves_caps(
    make_client, add_model, add_upstream, make_upstream_transport
):
    old_ts = datetime.now(timezone.utc) - timedelta(days=2)
    up = await add_upstream()
    await add_model(
        up,
        "keep",
        supports_vision=True,
        context_length=4096,
        reasoning_levels=["high"],
        discovered_at=old_ts,
    )

    c, _app = make_client(
        lambda u: httpx.AsyncClient(
            transport=make_upstream_transport(
                json_body={"object": "list", "data": [{"id": "keep"}, {"id": "fresh"}]}
            ),
            base_url=u.base_url,
        )
    )
    resp = await c.post(f"/api/upstreams/{up.id}/discover")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "ok": True,
        "added": ["fresh"],
        "updated": ["keep"],
        "removed": [],
        "error": None,
    }

    catalog = {m["model_id"]: m for m in (await c.get("/api/models")).json()}
    assert set(catalog) == {"keep", "fresh"}
    # capabilities are manual metadata: never overwritten by discover
    assert catalog["keep"]["supports_vision"] is True
    assert catalog["keep"]["context_length"] == 4096
    assert catalog["keep"]["reasoning_levels"] == ["high"]
    # ... but discovered_at is refreshed
    assert datetime.fromisoformat(catalog["keep"]["discovered_at"]) > old_ts
    assert catalog["fresh"]["supports_vision"] is False  # new row: defaults
    assert catalog["fresh"]["discovered_at"] is not None


async def test_discover_removes_vanished_models(
    make_client, add_model, add_upstream, make_upstream_transport
):
    up = await add_upstream()
    await add_model(up, "keep")
    await add_model(up, "vanished")

    c, _app = make_client(
        lambda u: httpx.AsyncClient(
            transport=make_upstream_transport(
                json_body={"object": "list", "data": [{"id": "keep"}]}
            ),
            base_url=u.base_url,
        )
    )
    body = (await c.post(f"/api/upstreams/{up.id}/discover")).json()
    assert body["ok"] is True
    assert body["added"] == []
    assert body["updated"] == ["keep"]
    assert body["removed"] == ["vanished"]
    catalog = (await c.get("/api/models")).json()
    assert [m["model_id"] for m in catalog] == ["keep"]


async def test_discover_connection_error(client, add_upstream):
    up = await add_upstream(name="dead-disc", base_url=INVALID_HOST)
    resp = await client.post(f"/api/upstreams/{up.id}/discover")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]
    assert body["added"] == []
    assert (await client.get("/api/models")).json() == []


# ------------------------------------------------------------------ model catalog


async def test_model_catalog_list_and_patch(client, add_model, add_upstream):
    up = await add_upstream(name="cat-up")
    model = await add_model(up, "catalog-model")

    listing = (await client.get("/api/models")).json()
    assert listing[0]["upstream_id"] == str(up.id)
    assert listing[0]["upstream_name"] == "cat-up"
    assert listing[0]["model_id"] == "catalog-model"

    resp = await client.patch(
        f"/api/models/{model.id}",
        json={
            "context_length": 8192,
            "supports_vision": True,
            "reasoning_levels": ["minimal", "low", "medium", "high", "xhigh", "max"],
        },
    )
    assert resp.status_code == 200
    out = resp.json()
    assert out["context_length"] == 8192
    assert out["supports_vision"] is True
    assert out["reasoning_levels"] == ["minimal", "low", "medium", "high", "xhigh", "max"]
    assert out["upstream_name"] == "cat-up"

    # context_length is nullable: null clears it
    cleared = await client.patch(
        f"/api/models/{model.id}", json={"context_length": None}
    )
    assert cleared.json()["context_length"] is None
    # untouched fields survive a partial patch
    assert cleared.json()["supports_vision"] is True


async def test_model_patch_rejects_bad_levels(client, add_model, add_upstream):
    up = await add_upstream()
    model = await add_model(up)
    resp = await client.patch(
        f"/api/models/{model.id}", json={"reasoning_levels": ["ultrathink"]}
    )
    assert resp.status_code == 422
    # levels unchanged
    assert (await client.get("/api/models")).json()[0]["reasoning_levels"] == []


async def test_model_patch_unknown_id_404(client):
    resp = await client.patch(f"/api/models/{uuid.uuid4()}", json={"supports_vision": True})
    assert resp.status_code == 404
