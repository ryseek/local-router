# local-router

Self-hosted, OpenAI-compatible **observability router** for local LLM inference.
Single entry point for coding harnesses/agents; single place to register
inference servers (vLLM, llama.cpp, Ollama, …). Requests are proxied by model
name; every request is measured: outcome, input/output/reasoning tokens,
time-to-first-token, prefill/decode speed. Metadata only — request/response
bodies are never stored. No auth (localhost-only by default).

## Quickstart

```sh
docker compose up --build -d     # router + postgres -> http://127.0.0.1:8000
```

Point a harness/agent at `http://127.0.0.1:8000/v1` (OpenAI-compatible
`/v1/chat/completions`, `/v1/responses`, `/v1/models`).

Add an inference server in the UI (`/upstreams` → Add) or via API:

```sh
curl -s localhost:8000/api/upstreams -X POST -H 'content-type: application/json' \
  -d '{"name":"vllm","base_url":"http://host.docker.internal:8001"}'
curl -s -X POST localhost:8000/api/upstreams/<id>/discover   # sync model catalog
```

Routing is by model name; several upstreams serving one model are
round-robined. No failover — if the picked upstream errors, the request errors.
Thinking depth (`reasoning_effort`, `chat_template_kwargs`, …) is pure
pass-through; vision/reasoning capabilities in the catalog only annotate the UI.

Try it without a real server: `uv run python scripts/demo_upstream.py` then
register `http://host.docker.internal:9999` (or `http://127.0.0.1:9999` in dev).

## Development

Prereqs: Docker, `uv`, Node ≥ 22.

```sh
make setup      # uv sync + npm ci
make db-test    # start postgres + create router_test
make test       # pytest        (make cov: + coverage gate)
make migrate    # alembic upgrade head
make dev        # API on :8000 (uvicorn --reload)
make web-dev    # SPA on :5173 with /api + /v1 proxied to :8000
```

## Metrics glossary

| Field | Definition |
|---|---|
| `ttft_ms` | proxy receive → first `data:` SSE payload line (comment keepalives ignored) |
| `prefill_tps` | `prompt_tokens / (ttft_ms/1000)` — streaming rows only |
| `decode_tps` | `completion_tokens / ((duration_ms − ttft_ms)/1000)` — streaming rows only |
| `token_source` | `upstream` = server `usage`; `estimated` = local tiktoken fallback (BPE counts are approximations); `mixed` = prompt upstream, completion estimated (stream cut before the usage chunk); `none` = no counts |
| `outcome` | `ok`, `cancelled` (client disconnected), `upstream_error`, `client_error`, `router_error` |

Stats endpoints: `/api/stats/summary?window=1h|24h|7d|30d`,
`/api/stats/series?window=&by=model|upstream`, request history at
`/api/requests` (keyset-paginated) — power the dashboard.

## Layout

```
src/app/        FastAPI backend (proxy/ chat+responses pipeline, admin/, stats/)
alembic/        schema migrations (async)
web/            React 19 + Vite + Tailwind v4 SPA (served by the router when built)
scripts/        demo_upstream.py (dev-only fake server)
tests/          pytest suite (needs `make db-test`)
```
