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


async def test_discovery_reflects_context_edits_and_clearing(client, add_upstream, add_model):
    up = await add_upstream()
    model = await add_model(up, model_id="qwen3.8-flash-next")

    for limit in (262000, 131072, None):
        response = await client.patch(
            f"/api/models/{model.id}", json={"context_length": limit}
        )
        assert response.status_code == 200
        entry = (await client.get("/v1/models")).json()["data"][0]
        if limit is None:
            assert "context_length" not in entry
            assert "max_model_len" not in entry
        else:
            assert entry["context_length"] == limit
            assert entry["max_model_len"] == limit


@pytest.mark.parametrize("limit", [None, 0, -1])
async def test_discovery_omits_unknown_or_invalid_limits(client, add_upstream, add_model, limit):
    up = await add_upstream()
    await add_model(up, context_length=limit)

    entry = (await client.get("/v1/models")).json()["data"][0]
    assert "context_length" not in entry
    assert "max_model_len" not in entry


async def test_discovery_keeps_context_attached_to_its_upstream(client, add_upstream, add_model):
    a = await add_upstream(name="alpha")
    b = await add_upstream(name="bravo")
    await add_model(a, model_id="shared", context_length=262000)
    await add_model(b, model_id="shared", context_length=32768)

    entries = (await client.get("/v1/models")).json()["data"]
    assert [(e["owned_by"], e["context_length"], e["max_model_len"]) for e in entries] == [
        ("alpha", 262000, 262000),
        ("bravo", 32768, 32768),
    ]


async def test_discovery_advertises_configured_capabilities(client, add_upstream, add_model):
    up = await add_upstream(api_key="never-publish-this")
    model = await add_model(up, model_id="qwen", context_length=262000,
                           max_output_tokens=65536, supports_tools=True,
                           supports_vision=True, reasoning_levels=["low", "medium", "xhigh"])
    entry = (await client.get("/v1/models")).json()["data"][0]
    assert entry["max_output_tokens"] == entry["max_new_tokens"] == 65536
    assert entry["top_provider"]["max_completion_tokens"] == 65536
    assert entry["input_modalities"] == ["text", "image"]
    assert entry["output_modalities"] == ["text"]
    assert entry["supports_function_calling"] is True
    assert entry["supports_reasoning"] is True
    assert entry["supported_reasoning_efforts"] == ["low", "medium", "xhigh"]
    assert entry["thinking"]["efforts"] == ["low", "medium", "xhigh"]
    assert "never-publish-this" not in str(entry)
    assert "base_url" not in entry
    response = await client.patch(f"/api/models/{model.id}", json={
        "max_output_tokens": None, "supports_tools": None, "supports_vision": False,
        "reasoning_levels": [],
    })
    assert response.status_code == 200
    entry = (await client.get("/v1/models")).json()["data"][0]
    assert "max_output_tokens" not in entry
    assert "supports_tools" not in entry
    assert "thinking" not in entry
    assert entry["supports_reasoning"] is False
    assert entry["input_modalities"] == ["text"]


@pytest.mark.parametrize("field", ["context_length", "max_output_tokens"])
@pytest.mark.parametrize("value", [0, -1, 2.5, True, "100", 2147483648])
async def test_token_limit_validation(client, add_upstream, add_model, field, value):
    model = await add_model(await add_upstream())
    response = await client.patch(f"/api/models/{model.id}", json={field: value})
    assert response.status_code == 422


async def test_output_limit_must_fit_context(client, add_upstream, add_model):
    model = await add_model(await add_upstream(), context_length=1000, max_output_tokens=500)
    for changes in ({"max_output_tokens": 1001}, {"context_length": 499}):
        response = await client.patch(f"/api/models/{model.id}", json=changes)
        assert response.status_code == 422
    response = await client.patch(f"/api/models/{model.id}", json={"context_length": 300, "max_output_tokens": 200})
    assert response.status_code == 200
