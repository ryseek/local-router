import { createDemoApi } from "./demo"

/** Typed fetch client — mirrors the backend (admin + stats) response shapes exactly. */

export type ReasoningLevel = "minimal" | "low" | "medium" | "high" | "xhigh" | "max"
export const REASONING_LEVELS: ReasoningLevel[] = [
  "minimal",
  "low",
  "medium",
  "high",
  "xhigh",
  "max",
]

export type StatsWindow = "1h" | "24h" | "7d" | "30d"
export type EndpointName = "chat" | "responses"
export type Outcome = "ok" | "cancelled" | "upstream_error" | "client_error" | "router_error"
export type TokenSource = "upstream" | "estimated" | "mixed" | "none"
export type Modality = "text" | "image"

export interface ModelOut {
  id: string
  model_id: string
  context_length: number | null
  max_output_tokens: number | null
  supports_tools: boolean | null
  input_price_per_million: number | null
  cached_input_price_per_million: number | null
  output_price_per_million: number | null
  supports_vision: boolean
  reasoning_levels: ReasoningLevel[]
  discovered_at: string | null
}

/** GET /api/models — flat catalog row (ModelOut + upstream attribution). */
export interface AdminModelOut extends ModelOut {
  upstream_id: string
  upstream_name: string
}

/** GET /api/upstreams item. Never exposes the api key — only has_api_key. */
export interface UpstreamOut {
  id: string
  name: string
  base_url: string
  has_api_key: boolean
  enabled: boolean
  native_token_stream: boolean
  created_at: string
  models: ModelOut[]
}

export interface UpstreamCreate {
  name: string
  base_url: string
  api_key?: string | null
  enabled?: boolean
  native_token_stream?: boolean
}

export interface UpstreamPatch {
  name?: string
  base_url?: string
  api_key?: string | null
  enabled?: boolean
  native_token_stream?: boolean
}

export interface ModelPatch {
  context_length?: number | null
  max_output_tokens?: number | null
  supports_tools?: boolean | null
  input_price_per_million?: number | null
  cached_input_price_per_million?: number | null
  output_price_per_million?: number | null
  supports_vision?: boolean
  reasoning_levels?: ReasoningLevel[]
}

export interface HealthResult {
  ok: boolean
  latency_ms: number
  error?: string | null
}

export interface DiscoverResult {
  ok: boolean
  added: string[]
  updated: string[]
  removed: string[]
  error?: string | null
}

/** One row of request_logs (GET /api/requests*). */
export interface RequestLog {
  id: string
  created_at: string
  endpoint: EndpointName
  requested_model: string
  upstream_id: string | null
  upstream_name: string | null
  stream: boolean
  outcome: Outcome
  status_code: number | null
  error: string | null
  prompt_tokens: number | null
  cached_prompt_tokens: number | null
  uncached_prompt_tokens: number | null
  uncached_prefill_tps: number | null
  completion_tokens: number | null
  reasoning_tokens: number | null
  token_source: TokenSource
  ttft_ms: number | null
  duration_ms: number
  prefill_tps: number | null
  decode_tps: number | null
  modality: Modality
  reasoning_effort: string | null
  client?: string | null
}

export interface RequestsPage {
  items: RequestLog[]
  next_cursor: string | null
}

export interface RequestFilters {
  limit?: number
  cursor?: string
  model?: string
  upstream_id?: string
  outcome?: Outcome | ""
  endpoint?: EndpointName | ""
  stream?: boolean
  modality?: Modality | ""
}

/** GET /api/stats/summary */
export interface StatsSummary {
  requests: number
  ok: number
  errors: number
  cancelled: number
  prompt_tokens: number
  completion_tokens: number
  reasoning_tokens: number
  prefill_tps_p50: number | null
  uncached_prefill_tps_p50: number | null
  prefill_tps_avg: number | null
  uncached_prefill_tps_avg: number | null
  cached_prompt_tokens: number
  uncached_prompt_tokens: number
  cache_hits: number
  cache_misses: number
  cache_unknown: number
  decode_tps_avg: number | null
  ttft_p50_ms: number | null
  ttft_p95_ms: number | null
  duration_p95_ms: number | null
}

/** One point of GET /api/stats/series (bucketed by minute/hour, named by model or upstream). */
export interface SeriesItem {
  bucket: string
  series_name: string
  requests: number
  prompt_tokens: number
  completion_tokens: number
  prefill_tps_p50: number | null
  uncached_prefill_tps_p50: number | null
  prefill_tps_avg: number | null
  uncached_prefill_tps_avg: number | null
  cached_prompt_tokens: number
  uncached_prompt_tokens: number
  cache_hits: number
  cache_misses: number
  cache_unknown: number
  decode_tps_avg: number | null
  ttft_p95_ms: number | null
}

export interface ServerCacheStats {
  upstream_id: string
  upstream_name: string
  status: string
  last_sample_at: string | null
  queried_tokens: number | null
  hit_tokens: number | null
  miss_tokens: number | null
  hit_rate: number | null
  observed_seconds: number
  observed_from: string | null
  observed_to: string | null
  unmeasured_samples: number
  window_seconds: number
}

export interface SavingsStats {
  currency: string
  configured_models: number
  requests: number
  priced_requests: number
  unpriced_requests: number
  unknown_cache_requests: number
  missing_token_requests: number
  estimated_token_requests: number
  input_tokens: number
  cached_input_tokens: number
  output_tokens: number
  input_cost: number
  cached_input_cost: number
  output_cost: number
  total_cost: number
}

export interface LiveStream {
  id: string
  model: string
  upstream: string
  endpoint: EndpointName
  phase: "waiting" | "streaming" | Outcome
  elapsed_ms: number
  finished_at_ms: number | null
  history: {
    unit: "tokens" | "events"
    points: [elapsedMs: number, cumulativeCount: number][]
  }
  ttft_ms: number | null
  output_events: number
  output_tokens: number | null
  tokens_per_second: number | null
  events_per_second: number | null
  response_bytes: number
  idle_ms: number | null
}

export interface LiveSnapshot {
  active_count: number
  total_tokens_per_second: number | null
  token_speed_status: "warming" | "unavailable" | "ready"
  waiting_count: number
  streaming_count: number
  items: LiveStream[]
  recent: LiveStream[]
}

/** GET /api/stats/usage/overview — lifetime totals for the usage header. */
export interface UsageOverview {
  requests: number
  ok: number
  errors: number
  cancelled: number
  sessions: number
  prompt_tokens: number
  completion_tokens: number
  cached_prompt_tokens: number
  cache_hits: number
  cache_misses: number
  cache_unknown: number
  decode_tps_weighted: number | null
  ttft_p95_ms: number | null
  duration_p95_ms: number | null
}

/** One GET /api/stats/usage/daily cell: a UTC calendar day within the past year. */
export interface UsageDay {
  day: string
  requests: number
  prompt_tokens: number
  completion_tokens: number
  tokens: number
  errors: number
}

/** GET /api/stats/usage/models — one 'By model' row. */
export interface UsageModelStat {
  model: string
  requests: number
  prompt_tokens: number
  completion_tokens: number
  cached_prompt_tokens: number
  cache_hits: number
  cache_misses: number
  prefill_tps_p50: number | null
  decode_tps_weighted: number | null
  errors: number
}

/** GET /api/stats/usage/upstreams — one 'Controller' row. */
export interface UsageUpstreamStat {
  upstream: string
  requests: number
  prompt_tokens: number
  completion_tokens: number
  decode_tps_weighted: number | null
  duration_p95_ms: number | null
  errors: number
}

/** GET /api/stats/usage/errors — failed outcomes grouped by (outcome, model). */
export interface UsageErrorRow {
  outcome: string
  model: string
  requests: number
  last_at: string
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = "ApiError"
    this.status = status
  }
}

function extractMessage(body: unknown, status: number, statusText: string): string {
  if (body && typeof body === "object") {
    const b = body as Record<string, unknown>
    // OpenAI error shape: {"error": {"message", "type", "code"}}
    const err = b["error"]
    if (err && typeof err === "object") {
      const msg = (err as Record<string, unknown>)["message"]
      if (typeof msg === "string" && msg) return msg
    }
    // FastAPI validation shape: {"detail": str | array}
    const detail = b["detail"]
    if (typeof detail === "string" && detail) return detail
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as Record<string, unknown>
      const loc = Array.isArray(first["loc"]) ? first["loc"].slice(1).join(".") : ""
      const msg = typeof first["msg"] === "string" ? (first["msg"] as string) : ""
      return loc ? `${loc}: ${msg}` : msg
    }
  }
  if (typeof body === "string" && body) return body
  return `HTTP ${status} ${statusText}`.trim()
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
  })
  let body: unknown = null
  const text = await res.text()
  if (text) {
    try {
      body = JSON.parse(text)
    } catch {
      body = text
    }
  }
  if (!res.ok) throw new ApiError(res.status, extractMessage(body, res.status, res.statusText))
  return body as T
}


function requestsQuery(filters: RequestFilters): string {
  const params = new URLSearchParams()
  if (filters.limit) params.set("limit", String(filters.limit))
  if (filters.cursor) params.set("cursor", filters.cursor)
  if (filters.model) params.set("model", filters.model)
  if (filters.upstream_id) params.set("upstream_id", filters.upstream_id)
  if (filters.outcome) params.set("outcome", filters.outcome)
  if (filters.endpoint) params.set("endpoint", filters.endpoint)
  if (filters.stream !== undefined) params.set("stream", String(filters.stream))
  if (filters.modality) params.set("modality", filters.modality)
  const q = params.toString()
  return q ? `?${q}` : ""
}

const httpApi = {
  // Admin: upstreams
  listUpstreams: () => request<UpstreamOut[]>("/api/upstreams"),
  createUpstream: (body: UpstreamCreate) =>
    request<UpstreamOut>("/api/upstreams", { method: "POST", body: JSON.stringify(body) }),
  updateUpstream: (id: string, body: UpstreamPatch) =>
    request<UpstreamOut>(`/api/upstreams/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteUpstream: (id: string) => request<void>(`/api/upstreams/${id}`, { method: "DELETE" }),
  checkHealth: (id: string) =>
    request<HealthResult>(`/api/upstreams/${id}/health`, { method: "POST" }),
  discover: (id: string) =>
    request<DiscoverResult>(`/api/upstreams/${id}/discover`, { method: "POST" }),

  // Admin: model catalog
  listModels: () => request<AdminModelOut[]>("/api/models"),
  patchModel: (id: string, body: ModelPatch) =>
    request<ModelOut>(`/api/models/${id}`, { method: "PATCH", body: JSON.stringify(body) }),

  // Stats
  savings: (window: StatsWindow) => request<SavingsStats>(`/api/stats/savings?window=${window}`),
  serverCache: (window: StatsWindow) => request<ServerCacheStats[]>(`/api/stats/server-cache?window=${window}`),
  live: (signal?: AbortSignal) => request<LiveSnapshot>("/api/stats/live", { signal }),
  summary: (window: StatsWindow) => request<StatsSummary>(`/api/stats/summary?window=${window}`),
  series: (window: StatsWindow, by: "model" | "upstream") =>
    request<SeriesItem[]>(`/api/stats/series?window=${window}&by=${by}`),
  listRequests: (filters: RequestFilters) =>
    request<RequestsPage>(`/api/requests${requestsQuery(filters)}`),
  getRequest: (id: string) => request<RequestLog>(`/api/requests/${id}`),

  // Usage dashboard (requests section) — lifetime aggregates
  usageOverview: () => request<UsageOverview>("/api/stats/usage/overview"),
  usageDaily: (days = 365) => request<UsageDay[]>(`/api/stats/usage/daily?days=${days}`),
  usageModels: () => request<UsageModelStat[]>("/api/stats/usage/models"),
  usageUpstreams: () => request<UsageUpstreamStat[]>("/api/stats/usage/upstreams"),
  usageErrors: () => request<UsageErrorRow[]>("/api/stats/usage/errors"),
}

export type RouterApi = typeof httpApi
export const api: RouterApi = import.meta.env.MODE === "demo" ? createDemoApi() : httpApi
