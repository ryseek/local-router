"""Allowlisted upstream capabilities and preservation of manual settings."""
import httpx
import pytest

from app.catalog import discovered_metadata


def test_common_metadata_aliases():
    assert discovered_metadata({
        "id": "m", "max_model_len": 8192,
        "top_provider": {"max_completion_tokens": 2048},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_reasoning_efforts": ["high", "low", "high", "unsupported"],
        "supports_function_calling": False, "api_key": "secret",
    }) == {"context_length": 8192, "max_output_tokens": 2048, "supports_vision": True,
           "supports_tools": False, "reasoning_levels": ["low", "high"]}


@pytest.mark.parametrize("bad", [None, True, -1, 0, 5.5, "8192", 2147483648])
def test_invalid_limits_omitted(bad):
    assert discovered_metadata({"max_model_len": bad, "max_output_tokens": bad}) == {}


def test_output_clamps_to_serving_context():
    assert discovered_metadata({"context_length": 1000, "max_new_tokens": 10000}) == {
        "context_length": 1000, "max_output_tokens": 1000,
    }


async def test_new_models_import_metadata_without_overwriting_manual_edits(
    make_client, make_upstream_transport, add_upstream,
):
    upstream = await add_upstream()
    transport = make_upstream_transport(json_body={"data": [{
        "id": "m", "context_length": 8192, "max_output_tokens": 2048,
        "supports_tools": True, "supports_vision": True, "reasoning_levels": ["high"],
    }]})
    client, _ = make_client(client_factory=lambda _up: httpx.AsyncClient(transport=transport, base_url="http://fake"))
    assert (await client.post(f"/api/upstreams/{upstream.id}/discover")).json()["ok"]
    row = (await client.get("/api/models")).json()[0]
    assert (row["context_length"], row["max_output_tokens"], row["supports_tools"]) == (8192, 2048, True)
    assert (await client.patch(f"/api/models/{row['id']}", json={"context_length": 4096, "max_output_tokens": None, "supports_tools": False})).status_code == 200
    await client.post(f"/api/upstreams/{upstream.id}/discover")
    row = (await client.get("/api/models")).json()[0]
    assert (row["context_length"], row["max_output_tokens"], row["supports_tools"]) == (4096, None, False)
