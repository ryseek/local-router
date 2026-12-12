# Gateway reference

[Quickstart](../README.md) · [Development](development.md)

## Routing

The inference server runs separately. Enter its root URL in **Upstreams**, then
choose **Discover** to fetch its `/v1/models` list. Discovery updates the catalog,
including removing models the server no longer lists. Check **Models** for the
IDs to use in requests.

Enable the endpoints you need on the inference server. The gateway forwards
Chat Completions and Responses to their matching upstream endpoints. It does
not translate between them.

Requests rotate among enabled servers that offer the requested model. A
failed request returns the error to the client. The router passes reasoning
options through unchanged. Model limits and capabilities inform clients
without changing inference settings or enforcing limits.

## Reverse proxies

Streaming replies on both API endpoints send `X-Accel-Buffering: no` and
`Cache-Control: no-cache, no-transform`, so nginx/OpenResty forwards output as it
arrives instead of collecting it into bursts. Keep `X-Accel-Buffering` enabled
in your reverse proxy (do not ignore it with `proxy_ignore_headers`). If your
proxy does not honor the header, disable response buffering for `/v1/` in its
configuration. The router requests uncompressed upstream streams and decodes
any upstream compression incrementally, without a fixed-size output buffer.

## Model discovery

`/v1/models` keeps OpenAI's `id`, `object`, `created`, and `owned_by` fields and
adds the following optional fields.

| Configured metadata | Advertised fields |
| --- | --- |
| Context tokens | `context_length`, `max_model_len` |
| Max output tokens | `max_output_tokens`, `max_completion_tokens`, `max_new_tokens`, `top_provider.max_completion_tokens` |
| Vision | `supports_vision`, `input_modalities`, `architecture.input_modalities` |
| Text output | `output_modalities`, `architecture.output_modalities` |
| Thinking levels | `supports_reasoning`, `reasoning_levels`, `supported_reasoning_efforts`, `thinking.efforts` |
| Tool calling | `supports_tools`, `supports_function_calling` |

Edit these values under **Upstreams**. Output limits must fit the configured
context window. Leave them blank when unknown. Tool support can be Unknown,
Supported, or Unsupported. Unknown output/tool fields are omitted from discovery. Recognized metadata is
imported for newly discovered upstream models. Rediscovery preserves existing
manual settings, including explicitly cleared fields. The response still has one
entry per enabled upstream/model pair, so shared model IDs should have consistent
capabilities across upstreams when clients deduplicate by ID.

Refresh the client's model list after changing metadata. Some clients use
their own capability defaults.

## Storage and access

Compose binds the router and database to loopback. Anyone who can reach the
router can use the inference API, change server URLs and read the request log.
Protect the entire service, including `/api`, if you share it.

PostgreSQL stores upstream URLs and API keys in plain text. It also stores
request metadata such as model ID, client user agent, timing, outcome and
token counts. Logs omit prompts and successful outputs. Failed requests can
include up to 500 characters of an upstream error response, which may echo
input. Treat the database and backups as sensitive.

`docker compose down` retains the database volume. Back it up before upgrading.
Rebuild with `docker compose up --build -d` to apply migrations on startup.

## Metrics glossary

| Field | Definition |
|---|---|
| `ttft_ms` | proxy receive → first generated text, reasoning, refusal, or tool-call delta. Role-only and lifecycle events are ignored |
| `prefill_tps` | `prompt_tokens / (ttft_ms/1000)` including cache reuse on streaming requests |
| `uncached_prefill_tps` | `uncached_prompt_tokens / (ttft_ms/1000)`. NULL when cache usage or token timing is unavailable |
| `cached_prompt_tokens` | Upstream-reported prompt tokens read from cache. NULL means unknown, 0 means an explicit miss |
| `uncached_prompt_tokens` | Upstream prompt count minus cached tokens, only when valid cache usage is reported |
| `decode_tps` | `(completion_tokens − 1) / ((duration_ms − ttft_ms)/1000)` — streaming rows with at least two output tokens. NULL when the implied rate exceeds 2,000 tok/s because buffered output can inflate this estimate |
| `token_source` | `upstream` = server `usage`. `estimated` = local tiktoken fallback (BPE counts are approximations). `mixed` = prompt upstream, completion estimated (stream cut before the usage chunk). `none` = no counts |
| `outcome` | `ok`, `cancelled` (client disconnected), `upstream_error`, `client_error`, `router_error` |

Prefill is an **end-to-end estimate**. Time to first
output includes queueing, network time, cache lookup, and first-token generation.
Effective throughput can be very high when most of the prompt is cached. The
dashboard defaults to uncached throughput and keeps effective throughput in a
separate view. Fully cached requests have zero uncached throughput.

Cache counts are read from `usage.prompt_tokens_details.cached_tokens` for Chat
Completions and `usage.input_tokens_details.cached_tokens` for Responses, for
both streaming and non-streaming replies. Missing, negative, or out-of-range
cache counts stay unknown. They are never estimated. On vLLM, enable usage
details with `--enable-prompt-tokens-details` (and configure prefix caching on
the server). Other upstreams must expose the compatible usage fields.

A **hit request** reuses at least one token. A **miss request** explicitly reports
zero. Partially cached requests count as hits while their fresh tokens still
contribute to the miss-token total. Token reuse is cached / (cached + uncached)
for reported requests only. The dashboard shows unknown requests and reporting
coverage so missing telemetry cannot inflate the apparent miss rate.

The dashboard reads `/api/stats/summary` and `/api/stats/series`. Both accept
a `window` of `1h`, `24h`, `7d` or `30d`. **Total tokens** shows the sum of logged
input and output tokens for that window, with each count shown underneath.
Input includes cached tokens and output includes reasoning tokens.
Series can be grouped by `model` or `upstream`. For individual requests, use the
cursor returned by `/api/requests`.
The **Usage** view counts a session for each distinct client user agent per
day. The heatmap uses UTC days.

## Estimated local AI savings

Expand a server under **Upstreams** to edit the comparison prices for
**Read**, **Cached read**, and **Output**, in USD per million tokens. Enter all
three prices (0 is valid for free tokens). Leave all three blank to disable the
estimate. These optional settings survive rediscovery for existing models.

The dashboard's savings widget follows the selected 1h/24h/7d/30d window and
uses `(uncached input × read price + cached input × cached-read price + output
× output price) / 1,000,000`. Reasoning tokens are already included in output.
This estimates cloud token cost avoided, excluding electricity and hardware.
Current prices apply to historical logs, matched by model and upstream. Editing
a price recalculates the estimate. Removed models/upstreams or incomplete price
settings are excluded and reported as unpriced requests.

All available logged usage is included, including cancelled/error requests and
estimated token counts. Unknown cache usage is priced at the regular read rate.
Missing token counts contribute zero. The widget reports these limitations and
pricing coverage. Server-wide cache counters do not fill in request usage.
The data is available at `/api/stats/savings?window=1h|24h|7d|30d`.

## Live streaming activity

The dashboard's **Live requests** inspector polls `/api/stats/live` once per
second while visible. The router records output as chunks arrive, so a stream
can finish between polls and still appear under **Recent requests**.
Select a row to keep inspecting it as new traffic arrives. **Follow** returns
to the first active stream or the latest completion when idle.

Select **Replay** on a finished stream to watch its timing at 0.1× to 2× speed.
Click or drag on the graph to seek, or use the arrow keys while it has focus.
Replay runs locally and never resends a request. The dashboard's **Pause**
button stops live refreshes. The router continues recording.

Each column covers the same fraction of the request, including the wait for
first output. The height shows output relative to the busiest column. With
continuous upstream counts, the chart shows reported token deltas. If counts
are missing, corrected, or only available at the end, it shows output events.
One event can contain several tokens. A final total can still supply the
token count and average decode speed. Network buffering can cause bursts.

The header shows tokens reported during the last complete second, including
streams that finished during that interval. Final-only totals don't count
toward live speed. Individual speeds average over time since first output.

For continuous per-request token counts on vLLM, either start it with
`--enable-force-include-usage`, or supply these options in each streamed Chat
Completions request.

```json
{"stream_options": {"include_usage": true, "continuous_usage_stats": true}}
```

The router preserves client-supplied options. When a streamed Chat Completions
request omits them, the router asks for final usage. Responses streams use the
total in `response.completed`.

For TensorFold servers, enable **Native token stream** only if
`tensorfold-native capabilities --json` lists `token_stream_versions: [1]`.
This adds `stream_options.tensorfold_token_stream_version: 1` to streamed
Chat Completions when the client has not set it. Unsupported servers may
reject the request.

The live API returns up to 50 active streams and the last 20 finished streams
per worker, including cancellations and errors. The default single worker
sees all traffic. Each stream has a `history.unit` of `tokens` or `events`
and `history.points` pairs of `[elapsed_ms, cumulative_count]`. Times begin
at millisecond resolution. Longer traces merge adjacent time buckets to
stay within 192 observations per stream. `finished_at_ms` is the Unix time
in milliseconds, or `null` while active.

Replay data contains timing and counts only. Restarting the worker clears
it. The database request log retains its usual summary metrics.

## Server prefix cache history

The router samples each enabled upstream's `/metrics` endpoint every 30 seconds,
using its configured base URL and API key. vLLM's `prefix_cache_queries_total`
and `prefix_cache_hits_total` counters measure server-wide token cache lookups,
including traffic from other clients. This collection works independently of
`--enable-prompt-tokens-details`. That flag is still needed for per-request cache
usage and uncached prefill estimates.

`/api/stats/server-cache?window=1h|24h|7d|30d` returns changes over **fully observed
intervals inside the selected window**, with observation duration and status per
upstream. The first sample establishes a baseline. Counter decreases, creation-
timestamp changes, engine/model changes, source-URL changes, failed scrapes, and
gaps longer than 90 seconds establish a new baseline instead of adding lifetime
totals. Baseline/interrupted samples are excluded and counted in the response.
A zero-query interval has no hit rate. The dashboard shows **Server prefix cache**
only for upstreams with measured lookups in the selected window, including those
with a 0% hit rate. The API still reports all enabled upstreams.

Samples persist across restarts for about 30 days. Removing a server deletes
its samples. Disabled servers are not polled. The sampler runs independently
of inference requests.
