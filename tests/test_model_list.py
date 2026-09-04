"""GET /v1/models — DB catalog in OpenAI list shape, enabled upstreams only."""

import pytest


async def test_model_list_shape_and_dedup(
    client, add_upstream, add_model
):
    a = await add_upstream(name="alpha", base_url="http://a")
    b = await add_upstream(name="bravo", base_url="http://b")
    await add_model(a, model_id="m1")
    await add_model(a, model_id="m2")
    await add_model(b, model_id="m1")

    resp = await client.get("/v1/models")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["object"] == "list"
    ids = [(d["id"], d["owned_by"]) for d in payload["data"]]
    # m1 appears once per serving upstream
    assert sorted(ids) == [("m1", "alpha"), ("m1", "bravo"), ("m2", "alpha")]
    for entry in payload["data"]:
        assert entry["object"] == "model"
        assert isinstance(entry["created"], int)


async def test_created_and_owned_by_match_upstream(client, add_upstream, add_model):
    up = await add_upstream(name="solo", base_url="http://s")
    await add_model(up, model_id="only-model")

    data = (await client.get("/v1/models")).json()["data"]
    assert len(data) == 1
    assert data[0]["id"] == "only-model"
    assert data[0]["owned_by"] == "solo"
    assert data[0]["created"] == int(up.created_at.timestamp())


async def test_disabled_upstream_models_hidden(client, add_upstream, add_model):
    off = await add_upstream(name="off", enabled=False)
    await add_model(off, model_id="hidden-model")

    data = (await client.get("/v1/models")).json()["data"]
    assert data == []
