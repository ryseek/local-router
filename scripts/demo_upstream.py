"""Fake OpenAI-compatible inference server for demo/manual e2e. Dev-only.

Run: uv run python scripts/demo_upstream.py  (host :9999)
Not copied into the router image (see Dockerfile/.dockerignore).
"""

import asyncio
import json

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI(title="demo-upstream")

WORDS = ["Hello", " from", " the", " demo", " server"]
CONTENT = "".join(WORDS)


def sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


@app.get("/v1/models")
async def models() -> dict:
    return {"object": "list", "data": [{"id": "demo-model"}, {"id": "demo-vision"}]}


@app.post("/v1/chat/completions")
async def chat(request: Request):
    body = await request.json()
    if not body.get("stream"):
        return JSONResponse(
            {
                "id": "cmpl-demo",
                "object": "chat.completion",
                "model": body.get("model", "demo-model"),
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": CONTENT},
                        "finish_reason": "stop",
                    }
                ],
                "usage": usage(),
            }
        )

    include_usage = (body.get("stream_options") or {}).get("include_usage")

    async def gen():
        for word in WORDS:
            yield sse(
                {"choices": [{"index": 0, "delta": {"content": word}}]}
            ).encode()
            await asyncio.sleep(0.05)
        yield sse({"choices": []}).encode()
        if include_usage:
            yield sse({"choices": [], "usage": usage()}).encode()
        yield b"data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/v1/responses")
async def responses(request: Request):
    body = await request.json()
    if not body.get("stream"):
        return JSONResponse(
            {
                "id": "resp-demo",
                "object": "response",
                "model": body.get("model", "demo-model"),
                "output": [],
                "output_text": CONTENT,
                "usage": usage(input_output=True),
            }
        )

    async def gen():
        for word in WORDS:
            yield sse({"type": "response.output_text.delta", "delta": word}).encode()
            await asyncio.sleep(0.05)
        yield sse({"type": "response.completed", "response": {"usage": usage(input_output=True)}}).encode()
        yield b"data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


def usage(input_output: bool = False) -> dict:
    if input_output:
        return {
            "input_tokens": 9,
            "output_tokens": 5,
            "output_tokens_details": {"reasoning_tokens": 2},
        }
    return {
        "prompt_tokens": 9,
        "completion_tokens": 5,
        "completion_tokens_details": {"reasoning_tokens": 2},
    }


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=9999)
