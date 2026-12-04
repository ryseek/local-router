"""POST /v1/chat/completions — and the shared proxy pipeline responses.py reuses.

Contract (plan Phase 2): buffered JSON parse; typed read of `model`/`stream`
only, everything else passed through untouched; `stream_options.include_usage`
injected for streams unless the client set it; auth comes solely from the
registered upstream's api_key. Every outcome — ok / client_error /
router_error / upstream_error / cancelled — lands in request_logs; stream
recording lives in the pump generator's `finally` so client disconnects count.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import time
import uuid
from typing import Any, Literal

import anyio
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, ValidationError

from ..db import session_scope
from ..errors import RouterError, openai_error
from ..resolve import resolve
from .live import LiveStreams
from .metrics import write_request_log
from .sse import SseScanner, normalize_usage
from .tokens import count_images, estimate_completion, estimate_prompt

logger = logging.getLogger("app.proxy.chat")
router = APIRouter()

ERROR_BODY_LIMIT = 500

EndpointKind = Literal["chat", "responses"]


@dataclasses.dataclass(frozen=True)
class EndpointSpec:
    kind: EndpointKind
    path: str
    adapter: str
    required_field: str  # "messages" | "input"
    inject_stream_options: bool

    @property
    def is_responses(self) -> bool:
        return self.kind == "responses"


_CHAT = EndpointSpec(
    kind="chat",
    path="/v1/chat/completions",
    adapter="chat",
    required_field="messages",
    inject_stream_options=True,
)


class _ProxyBody(BaseModel):
    """Typed read of the only fields the router itself needs."""

    model_config = ConfigDict(extra="ignore")

    model: str
    stream: bool = False


def _stream_options_to_inject(
    body: dict, spec: EndpointSpec, native_token_stream: bool
) -> dict[str, Any] | None:
    """The stream_options a streamed request should carry, or None to keep the
    client's body untouched.

    `include_usage` keeps its original rule: injected only when the client sent
    no stream_options at all. The native exact-token-stream version (TensorFold
    family) is merged into client-supplied options for flagged chat upstreams
    and never overrides a client-set value.
    """
    existing = body.get("stream_options")
    has_key = "stream_options" in body
    inject_include = spec.inject_stream_options and not has_key
    inject_tokens = native_token_stream and spec.kind == "chat" and (
        not has_key
        or (isinstance(existing, dict) and "tensorfold_token_stream_version" not in existing)
    )
    if not inject_include and not inject_tokens:
        return None
    options: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
    if inject_include:
        options["include_usage"] = True
    if inject_tokens:
        options["tensorfold_token_stream_version"] = 1
    return options


@router.post("/chat/completions")
async def chat_completions(request: Request) -> Response:
    return await proxy_request(request, _CHAT)


async def proxy_request(request: Request, spec: EndpointSpec) -> Response:
    t0 = time.monotonic()
    ua = request.headers.get("user-agent")

    raw = await request.body()
    try:
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
    except Exception:
        await _reject(
            t0,
            spec,
            requested_model="",
            stream=False,
            ua=ua,
            outcome="router_error",
            error="Invalid JSON in request body",
        )
        raise RouterError(400, "Invalid JSON in request body")

    try:
        parsed = _ProxyBody.model_validate(body)
    except ValidationError:
        msg = "Missing or invalid 'model': a non-empty string is required"
        await _reject(
            t0,
            spec,
            requested_model=body.get("model") if isinstance(body.get("model"), str) else "",
            stream=False,
            ua=ua,
            outcome="client_error",
            error=msg,
        )
        raise RouterError(400, msg)

    stream = parsed.stream
    prompt_src = body.get(spec.required_field)
    reasoning_effort = body.get("reasoning_effort")
    base: dict[str, Any] = dict(
        endpoint=spec.kind,
        requested_model=parsed.model,
        stream=stream,
        modality="image" if count_images(prompt_src) > 0 else "text",
        reasoning_effort=reasoning_effort if isinstance(reasoning_effort, str) else None,
        client=ua,
    )

    if not _required_field_ok(prompt_src, spec):
        msg = f"'{spec.required_field}' is required"
        await write_request_log(
            t0=t0,
            outcome="client_error",
            status_code=400,
            error=msg,
            token_source="none",
            **base,
        )
        raise RouterError(400, msg)

    try:
        async with session_scope() as session:
            upstream, client = await resolve(request.app, session, parsed.model)
    except RouterError as exc:
        await write_request_log(
            t0=t0,
            outcome="router_error",
            status_code=exc.status_code,
            error=exc.message,
            token_source="none",
            **base,
        )
        raise
    upstream_id: uuid.UUID = upstream.id
    upstream_name: str = upstream.name
    native_token_stream: bool = bool(upstream.native_token_stream)

    headers = {"content-type": "application/json"}
    if upstream.api_key:
        headers["authorization"] = f"Bearer {upstream.api_key}"

    payload = raw
    if stream:
        options = _stream_options_to_inject(body, spec, native_token_stream)
        if options is not None:
            payload = json.dumps(
                {**body, "stream_options": options}, ensure_ascii=False
            ).encode("utf-8")

    kwargs = dict(
        t0=t0,
        spec=spec,
        base=base,
        prompt_src=prompt_src,
        upstream_id=upstream_id,
        upstream_name=upstream_name,
        client=client,
        headers=headers,
        payload=payload,
    )
    if stream:
        return await _handle_stream(live=request.app.state.live_streams, **kwargs)
    return await _handle_nonstream(**kwargs)


# -- shared helpers ---------------------------------------------------------


def _required_field_ok(value: Any, spec: EndpointSpec) -> bool:
    if spec.is_responses:
        return isinstance(value, (str, list))  # responses take a string or array
    return isinstance(value, list)


async def _reject(
    t0: float,
    spec: EndpointSpec,
    *,
    requested_model: str,
    stream: bool,
    ua: str | None,
    outcome: str,
    error: str,
    modality: str = "text",
    reasoning_effort: str | None = None,
) -> None:
    await write_request_log(
        t0=t0,
        endpoint=spec.kind,
        requested_model=requested_model,
        stream=stream,
        outcome=outcome,
        status_code=400,
        error=error,
        token_source="none",
        modality=modality,
        reasoning_effort=reasoning_effort,
        client=ua,
    )


def _finalize_tokens(
    spec: EndpointSpec,
    prompt_src: Any,
    usage: dict | None,
    completion_text: str,
) -> tuple[int | None, int | None, int | None, str]:
    """Upstream usage wins; missing pieces are estimated. Never both-NULL on ok."""
    p = usage.get("prompt_tokens") if usage else None
    c = usage.get("completion_tokens") if usage else None
    r = usage.get("reasoning_tokens") if usage else None
    if p is not None and c is not None:
        return p, c, r, "upstream"
    source = "estimated" if p is None and c is None else "mixed"
    if p is None:
        p = estimate_prompt(prompt_src, is_responses=spec.is_responses)
    if c is None:
        c = estimate_completion(completion_text)
    return p, c, r, source


def _completion_text_from_json(obj: Any, spec: EndpointSpec) -> str:
    if not isinstance(obj, dict):
        return ""
    if spec.is_responses:
        texts: list[str] = []
        output = obj.get("output")
        if isinstance(output, list):
            for item in output:
                content = item.get("content") if isinstance(item, dict) else None
                if isinstance(content, list):
                    texts.extend(
                        part["text"]
                        for part in content
                        if isinstance(part, dict) and isinstance(part.get("text"), str)
                    )
        return "".join(texts)
    choices = obj.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            return message["content"]
    return ""


async def _upstream_connect_error(t0: float, base: dict, upstream_id: uuid.UUID, upstream_name: str, exc: Exception) -> Response:
    timeout = isinstance(exc, httpx.TimeoutException)
    status = 504 if timeout else 502
    err_type = "timeout" if timeout else "upstream_error"
    msg = ("Upstream request timed out: " if timeout else "Upstream request failed: ") + f"{type(exc).__name__}: {exc}"
    await write_request_log(
        t0=t0,
        outcome="upstream_error",
        status_code=status,
        error=msg[:ERROR_BODY_LIMIT],
        token_source="none",
        upstream_id=upstream_id,
        upstream_name=upstream_name,
        **base,
    )
    return openai_error(status, msg, err_type)


# -- non-stream --------------------------------------------------------------


async def _handle_nonstream(
    *,
    t0: float,
    spec: EndpointSpec,
    base: dict,
    prompt_src: Any,
    upstream_id: uuid.UUID,
    upstream_name: str,
    client: httpx.AsyncClient,
    headers: dict,
    payload: bytes,
) -> Response:
    try:
        upstream_resp = await client.post(spec.path, content=payload, headers=headers)
    except httpx.HTTPError as exc:
        return await _upstream_connect_error(t0, base, upstream_id, upstream_name, exc)

    status = upstream_resp.status_code
    content = upstream_resp.content
    usage = None
    if 200 <= status < 300:
        try:
            obj = json.loads(content)
        except ValueError:
            obj = None
        usage = None
        if isinstance(obj, dict) and isinstance(obj.get("usage"), dict):
            usage = normalize_usage(obj["usage"], spec.adapter)
        p, c, r, source = _finalize_tokens(
            spec, prompt_src, usage, _completion_text_from_json(obj, spec)
        )
        outcome: str | None = "ok"
        error: str | None = None
    else:
        p = c = r = None
        source = "none"
        outcome = "upstream_error"
        error = content.decode("utf-8", "replace")[:ERROR_BODY_LIMIT]

    await write_request_log(
        t0=t0,
        outcome=outcome,
        status_code=status,
        error=error,
        prompt_tokens=p,
        cached_prompt_tokens=usage.get("cached_prompt_tokens") if usage else None,
        completion_tokens=c,
        reasoning_tokens=r,
        token_source=source,
        upstream_id=upstream_id,
        upstream_name=upstream_name,
        **base,
    )
    return Response(
        content=content,
        status_code=status,
        media_type=upstream_resp.headers.get("content-type"),
    )


# -- stream ------------------------------------------------------------------


class _LiveStreamingResponse(StreamingResponse):
    """Also clean up when a client disconnects before the pump starts."""
    def __init__(self, *args, live: LiveStreams, live_id: str, upstream_resp: httpx.Response, **kwargs):
        super().__init__(*args, **kwargs)
        self.live = live
        self.live_id = live_id
        self.upstream_resp = upstream_resp

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            # aclose first so a pump that ran owns the outcome; the forced
            # "cancelled" only covers the pump-never-started case (idempotent).
            with anyio.CancelScope(shield=True):
                try:
                    await self.body_iterator.aclose()
                finally:
                    await self.upstream_resp.aclose()
            self.live.finish(self.live_id, "cancelled")


async def _handle_stream(*, live: LiveStreams, **kwargs) -> Response:
    live_id = live.start(
        model=kwargs["base"]["requested_model"], upstream=kwargs["upstream_name"],
        endpoint=kwargs["spec"].kind, t0=kwargs["t0"],
    )
    try:
        response = await _open_stream(live=live, live_id=live_id, **kwargs)
        if not isinstance(response, _LiveStreamingResponse):
            live.finish(live_id, "upstream_error")
        return response
    except (asyncio.CancelledError, GeneratorExit):
        live.finish(live_id, "cancelled")
        raise
    except Exception:
        live.finish(live_id, "router_error")
        raise


async def _open_stream(
    *,
    live: LiveStreams,
    live_id: str,
    t0: float,
    spec: EndpointSpec,
    base: dict,
    prompt_src: Any,
    upstream_id: uuid.UUID,
    upstream_name: str,
    client: httpx.AsyncClient,
    headers: dict,
    payload: bytes,
) -> Response:
    try:
        # Compression can collect small SSE writes before releasing them. Ask
        # for identity, but still decode incrementally if an upstream ignores it.
        upstream_req = client.build_request(
            "POST", spec.path, content=payload,
            headers={**headers, "accept-encoding": "identity"},
        )
        upstream_resp = await client.send(upstream_req, stream=True)
    except httpx.HTTPError as exc:
        return await _upstream_connect_error(t0, base, upstream_id, upstream_name, exc)

    if upstream_resp.status_code >= 400:
        # Typical JSON error body: pass through status + bytes + content-type.
        content = await upstream_resp.aread()
        await upstream_resp.aclose()
        await write_request_log(
            t0=t0,
            outcome="upstream_error",
            status_code=upstream_resp.status_code,
            error=content.decode("utf-8", "replace")[:ERROR_BODY_LIMIT],
            token_source="none",
            upstream_id=upstream_id,
            upstream_name=upstream_name,
            **base,
        )
        return Response(
            content=content,
            status_code=upstream_resp.status_code,
            media_type=upstream_resp.headers.get("content-type"),
        )

    scanner = SseScanner(spec.adapter)

    async def pump():
        outcome: str = "ok"
        error: str | None = None
        try:
            # No chunk_size: forward each available decoded chunk immediately.
            # Raw compressed bytes would corrupt SSE because we don't forward
            # the upstream Content-Encoding header.
            async for chunk in upstream_resp.aiter_bytes():
                scanner.feed(chunk)
                live.update(live_id, size=len(chunk), first_token_at=scanner.first_token_at,
                            output_events=scanner.output_events, output_tokens=scanner.output_tokens,
                            has_live_usage=scanner.has_live_usage)
                yield chunk
        except (asyncio.CancelledError, GeneratorExit):
            # Client hung up. If the upstream already declared its logical end
            # (finish_reason / response.completed), the full response was
            # generated — agents routinely cut the connection right after the
            # final frame instead of draining the usage/[DONE] tail.
            outcome = "ok" if scanner.stream_finished else "cancelled"
            raise
        except httpx.HTTPError as exc:
            outcome = "upstream_error"
            error = f"Upstream stream failed: {type(exc).__name__}: {exc}"[:ERROR_BODY_LIMIT]
            raise
        except Exception as exc:
            outcome = "router_error"
            error = f"{type(exc).__name__}: {exc}"[:ERROR_BODY_LIMIT]
            raise
        finally:
            metrics = scanner.metrics()
            live.update(live_id, size=0, first_token_at=metrics.first_token_at,
                        output_events=scanner.output_events, output_tokens=scanner.output_tokens,
                        has_live_usage=scanner.has_live_usage)
            live.finish(live_id, outcome)
            # Records on success, upstream errors, AND client disconnects.
            with anyio.CancelScope(shield=True):
                await upstream_resp.aclose()
                metrics = scanner.metrics()
                p, c, r, source = _finalize_tokens(
                    spec, prompt_src, metrics.usage, metrics.completion_text
                )
                await write_request_log(
                    t0=t0,
                    outcome=outcome,
                    status_code=upstream_resp.status_code,
                    error=error,
                    prompt_tokens=p,
                    cached_prompt_tokens=metrics.usage.get("cached_prompt_tokens") if metrics.usage else None,
                    completion_tokens=c,
                    reasoning_tokens=r,
                    token_source=source,
                    first_data_at=metrics.first_token_at,
                    upstream_id=upstream_id,
                    upstream_name=upstream_name,
                    **base,
                )

    return _LiveStreamingResponse(
        pump(),
        live=live, live_id=live_id, upstream_resp=upstream_resp,
        media_type=upstream_resp.headers.get("content-type") or "text/event-stream",
        headers={
            # nginx/OpenResty otherwise buffers SSE into multi-second bursts.
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache, no-transform",
        },
    )
