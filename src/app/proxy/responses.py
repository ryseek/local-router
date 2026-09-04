"""POST /v1/responses — same pipeline as chat, Responses-API dialect only."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import Response

from .chat import EndpointSpec, proxy_request

router = APIRouter()

_RESPONSES = EndpointSpec(
    kind="responses",
    path="/v1/responses",
    adapter="responses",
    required_field="input",
    inject_stream_options=False,  # Responses streams report usage natively
)


@router.post("/responses")
async def create_response(request: Request) -> Response:
    return await proxy_request(request, _RESPONSES)
