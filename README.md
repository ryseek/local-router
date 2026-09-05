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
| `ttft_ms` | proxy receive → first generated text, reasoning, refusal, or tool-call delta; role-only and lifecycle events are ignored |
| `prefill_tps` | Effective throughput: `prompt_tokens / (ttft_ms/1000)`, including cache reuse — streaming rows only |
| `uncached_prefill_tps` | Cache-adjusted estimate: `uncached_prompt_tokens / (ttft_ms/1000)`; NULL when cache usage or token timing is unavailable |
| `cached_prompt_tokens` | Upstream-reported prompt tokens read from cache; NULL means unknown, 0 means an explicit miss |
| `uncached_prompt_tokens` | Upstream prompt count minus cached tokens, only when valid cache usage is reported |
| `decode_tps` | `completion_tokens / ((duration_ms − ttft_ms)/1000)` — streaming rows only |
| `token_source` | `upstream` = server `usage`; `estimated` = local tiktoken fallback (BPE counts are approximations); `mixed` = prompt upstream, completion estimated (stream cut before the usage chunk); `none` = no counts |
| `outcome` | `ok`, `cancelled` (client disconnected), `upstream_error`, `client_error`, `router_error` |

Prefill is an **end-to-end estimate**, not an engine benchmark: time to first
output includes queueing, network time, cache lookup, and first-token generation.
Effective throughput can be very high when most of the prompt is cached. The
dashboard defaults to uncached throughput and keeps effective throughput in a
separate view. Fully cached requests have zero uncached throughput.

Cache counts are read from `usage.prompt_tokens_details.cached_tokens` for Chat
Completions and `usage.input_tokens_details.cached_tokens` for Responses, for
both streaming and non-streaming replies. Missing, negative, or out-of-range
cache counts stay unknown; they are never estimated. On vLLM, enable usage
details with `--enable-prompt-tokens-details` (and configure prefix caching on
the server). Other upstreams must expose the compatible usage fields.

A **hit request** reuses at least one token; a **miss request** explicitly reports
zero. Partially cached requests count as hits while their fresh tokens still
contribute to the miss-token total. Token reuse is cached / (cached + uncached)
for reported requests only. The dashboard shows unknown requests and reporting
coverage so missing telemetry cannot inflate the apparent miss rate.

Migration `0003` adds nullable cache columns; existing history stays unknown.
Older `ttft_ms` and effective rates retain the previous first-SSE-event timing;
only new requests use the corrected first-generated-output timing. Run
`make migrate` and rebuild/restart the app when upgrading (Docker runs migrations
at startup). Cache-aware statistics populate as new requests arrive.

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

## Live streaming activity

The dashboard's **Live streams** panel polls `/api/stats/live` once per second.
It shows requests waiting for their first generated output, active streams,
elapsed time, TTFT, output event counts, and average events/second. An output
event is a non-empty text, reasoning, refusal, or tool-call delta, **not a token**.
Motion follows received output; quiet streams show how long output has paused.
The live view can be paused and automatically stops polling/animating when
hidden or offscreen. Reduced-motion preferences disable the animation.

Activity is metadata-only and held in memory, independent of database logging.
The endpoint returns up to 50 active rows (counts include all active requests)
and 20 recent completions retained for at most 15 seconds; the dashboard shows
the latest three completions. Success, upstream errors, and client disconnects
remove requests from the active list. Restarting the router clears live activity.
This uses the project's default **single-worker** deployment: multiple workers
or replicas would need a shared activity store to provide a combined live view.

## Server prefix cache history

The router samples each enabled upstream's `/metrics` endpoint every 30 seconds,
using its configured base URL and API key. vLLM's `prefix_cache_queries_total`
and `prefix_cache_hits_total` counters measure server-wide token cache lookups,
including traffic from other clients. This collection works independently of
`--enable-prompt-tokens-details`; that flag is still needed for per-request cache
usage and uncached prefill estimates.

`/api/stats/server-cache?window=1h|24h|7d|30d` returns changes over **fully observed
intervals inside the selected window**, with observation duration and status per
upstream. The first sample establishes a baseline. Counter decreases, creation-
timestamp changes, engine/model changes, source-URL changes, failed scrapes, and
gaps longer than 90 seconds establish a new baseline instead of adding lifetime
totals. Baseline/interrupted samples are excluded and counted in the response.
A zero-query interval has no hit rate; it is not reported as a 0% hit rate.

Migration `0004` adds `server_cache_samples`. Samples and baselines persist across
router restarts and expire after 30 days plus a small boundary allowance. Deleted
upstreams cascade-delete their samples; disabled upstreams are not polled. The
sampler starts and stops with the API process, bounds response size and timeouts,
and does not run in the inference request path. Collection begins after upgrade;
older server history cannot be recovered from lifetime counters. Serving this
endpoint never triggers an upstream request.

The dashboard uses **median (p50)** uncached prefill estimates and total prompt
throughput for the headline/chart, alongside **p95 TTFT**. API fields
`uncached_prefill_tps_p50` and `prefill_tps_p50` are additive; the original `*_avg`
fields remain available for existing consumers. Total prompt throughput includes
cached tokens. Server cache counters never fill in unknown request cache data.
