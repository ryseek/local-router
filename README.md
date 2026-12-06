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
pass-through. Model limits and capabilities are advertised to connected agents;
they do not reconfigure the inference server or gate requests in the router.

Streaming replies on both API endpoints send `X-Accel-Buffering: no` and
`Cache-Control: no-cache, no-transform`, so nginx/OpenResty forwards output as it
arrives instead of collecting it into bursts. Keep `X-Accel-Buffering` enabled
in your reverse proxy (do not ignore it with `proxy_ignore_headers`). If your
proxy does not honor the header, disable response buffering for `/v1/` in its
configuration. The router requests uncompressed upstream streams and decodes
any upstream compression incrementally, without a fixed-size output buffer.

`/v1/models` keeps OpenAI's `id`, `object`, `created`, and `owned_by` fields and
adds optional discovery extensions (OpenAI does not standardize capability
fields on its model object):

| Configured metadata | Advertised fields |
| --- | --- |
| Context tokens | `context_length`, `max_model_len` |
| Max output tokens | `max_output_tokens`, `max_completion_tokens`, `max_new_tokens`, `top_provider.max_completion_tokens` |
| Vision | `supports_vision`, `input_modalities`, `architecture.input_modalities` |
| Text output | `output_modalities`, `architecture.output_modalities` |
| Thinking levels | `supports_reasoning`, `reasoning_levels`, `supported_reasoning_efforts`, `thinking.efforts` |
| Tool calling | `supports_tools`, `supports_function_calling` |

Edit these values under **Upstreams**. Output limits must fit the configured
context window; leave them blank when unknown. Tool support can be Unknown,
Supported, or Unsupported. Unknown output/tool fields are omitted from discovery;
no model-specific defaults or pricing are invented. Recognized metadata is
imported for newly discovered upstream models. Rediscovery preserves existing
manual settings, including explicitly cleared fields. The response still has one
entry per enabled upstream/model pair, so shared model IDs should have consistent
capabilities across upstreams when clients deduplicate by ID.

After changing metadata, refresh the client's discovery cache and restart
existing sessions as needed (`omp models refresh` for Oh My Pi). OMP 18.1.10's
`openai-models-list` discovery reads serving context and image modalities, but
continues to infer output limits and thinking levels from its own model catalog.
Those fields are advertised by the router for consumers that support them;
exposing them does not make clients honor fields they do not parse.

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
| `decode_tps` | `(completion_tokens − 1) / ((duration_ms − ttft_ms)/1000)` — streaming rows with at least two output tokens; NULL when the implied rate exceeds 2000 tok/s, i.e. the upstream flushed a buffered response at once rather than streaming (some TensorFold playout buffers do) |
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

## Estimated local AI savings

Expand an upstream under **Upstreams** to edit each model's comparison prices:
**Read**, **Cached read**, and **Output**, in USD per million tokens. Enter all
three prices (0 is valid for free tokens); leave all three blank to disable the
estimate. These optional settings survive rediscovery for existing models.

The dashboard's savings widget follows the selected 1h/24h/7d/30d window and
uses `(uncached input × read price + cached input × cached-read price + output
× output price) / 1,000,000`. Reasoning tokens are already included in output.
This estimates cloud token cost avoided, excluding electricity and hardware.
Current prices apply to historical logs, matched by model and upstream; editing
a price recalculates the estimate. Removed models/upstreams or incomplete price
settings are excluded and reported as unpriced requests.

All available logged usage is included, including cancelled/error requests and
estimated token counts. Unknown cache usage is priced at the regular read rate;
missing token counts contribute zero. The widget reports these limitations and
pricing coverage. Server-wide cache counters do not fill in request usage.
The data is available at `/api/stats/savings?window=1h|24h|7d|30d`.

The **Requests** tab displays one page at a time, with 25/50/100 rows and
First/Previous/Next controls above and below the table. Filters and page-size
changes return to page one; scrolling never fetches or appends additional
pages. Migration `0007` adds the
optional prices and a `(created_at, id)` index for cursor pagination.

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
elapsed time, TTFT, upstream-reported output tokens, and average tokens/second.
The headline shows **Total speed (t/s)** and **Active connections**, with rolling
digits and updates every second. Active connections counts all in-flight
requests, including those waiting for output. Total speed sums reported token
increases in the last complete one-second interval, including requests that
finished in that interval; it is not the sum of per-request average speeds.
Buckets follow server monotonic time and remain stable across multiple viewers.
The first live usage report establishes a baseline; final-only usage is never
treated as a burst of live generation. Speed shows unavailable for intervals
without full token reporting, and zero for fully measured idle intervals.
It measures received reports, so upstream/network buffering can produce bursts.

If the upstream does not report token usage, the row shows output events and average
events/second instead. An output event is a non-empty text, reasoning, refusal,
or tool-call delta, **not a token**. No tokenizer estimates enter the live view.
If usage arrives only at completion, the finished row switches to that final
token total. Cancelled requests retain their last reported count.
Motion follows received output; quiet streams show how long output has paused.
The live view can be paused and automatically stops polling/animating when
hidden or offscreen. Reduced-motion preferences disable the animation.

For continuous per-request token counts on vLLM, either start it with
`--enable-force-include-usage`, or supply these options in each streamed Chat
Completions request:

```json
{"stream_options": {"include_usage": true, "continuous_usage_stats": true}}
```

The router preserves client-supplied options. It requests final usage when
Chat Completions options are absent, but does not inject the vLLM-specific
continuous option into requests for other compatible servers. Responses
streams use the token total in `response.completed`. The live API adds nullable
`output_tokens` and `tokens_per_second`; existing event fields remain available.
Top-level `total_tokens_per_second` and `token_speed_status` expose the interval
total and its availability (`warming`, `unavailable`, or `ready`). Row rates
are averages since the first generated output, using the same
`(output_tokens - 1) / generation_seconds` convention as request-log decode speed.

TensorFold-family servers report exact token counts mid-request through their
native token-stream extension instead of vLLM's continuous usage. Flag such an
upstream with **Native token stream** (API field `native_token_stream`,
migration `0009`); the router then merges
`stream_options.tensorfold_token_stream_version: 1` into streamed Chat
Completions requests for it — never overriding a client-supplied value — and
the engine's per-chunk `tensorfold_stream.token_count` anchors feed the live
view exactly like continuous usage. The engine must support the extension
(`tensorfold-native capabilities --json` reports `token_stream_versions: [1]`);
servers that reject the option answer HTTP 400, so only flag servers that
support it. Responses streams and non-streamed requests are never touched.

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

## Decode measurement corrections

The first generated token is included in TTFT, so decode throughput counts only
subsequent output tokens. One-token responses have no observable decode rate and
show as unavailable, even when a usage/termination event arrives a millisecond
later. No arbitrary throughput ceiling is applied. This remains an end-to-end
estimate: stream completion includes network and cleanup overhead, and batched
output chunks are not individual token timestamps.

Migration `0005` adds output/tool metadata. Migration `0006` recomputes previously
stored decode rates from their original counts and timings, removing historical
one-token spikes from charts and summaries without deleting request records.
Run `alembic upgrade head` when deploying this version.
