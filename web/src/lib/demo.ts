import type { LiveStream, RequestLog, RouterApi, StatsWindow, UpstreamOut } from "./api"
import { catalog, group, history, hour, iso, model, totals, windows } from "./demo-data"
import { outputAt } from "./stream-history"

function required<T>(value: T | undefined): T {
  if (!value) throw new Error("Sample record not found")
  return value
}

// Deterministic cumulative samples, including the same trace after a stream
// moves from live to recent. Include a short request between dashboard polls.
function demoStream(server: UpstreamOut, start: number, elapsed: number, done: boolean): LiveStream {
  const fast = elapsed < 1000 && done
  const first = fast ? 80 : 240
  const rate = fast ? 250 : server.id === "mini" ? 40 : 74
  const interval = fast ? 20 : 250
  const points: LiveStream["history"]["points"] = []
  let tokens = 0
  for (let t = first; t <= elapsed; t += interval) {
    const phase = fast ? t / interval : t / 900
    const speed = rate * (1 + 0.25 * Math.sin(phase * 1.4) + 0.16 * Math.cos(phase * 0.7))
    tokens += t === first ? 1 : Math.round(speed * interval / 1000)
    points.push([t, tokens])
  }
  const events = points.length
  const seconds = (elapsed - first) / 1000
  return {
    id: `${start.toString(16).slice(-8)}-${server.id}`, upstream: server.name, model: server.models[0].model_id,
    endpoint: "chat", phase: done ? "ok" : tokens ? "streaming" : "waiting",
    elapsed_ms: elapsed, finished_at_ms: done ? start + elapsed : null, ttft_ms: tokens ? first : null,
    history: { unit: "tokens", points }, output_tokens: tokens || null, output_events: events,
    tokens_per_second: tokens > 1 ? (tokens - 1) / seconds : null,
    events_per_second: events > 1 ? (events - 1) / seconds : null,
    response_bytes: events * 150, idle_ms: tokens ? elapsed - points.at(-1)![0] : null,
  }
}

// All state belongs to this page load. Never contact an entered URL or persist a key.
export function createDemoApi(now = Date.now()): RouterApi {
  const servers = catalog(now)
  const rows = history(now, servers)
  const server = (id: string) => required(servers.find(s => s.id === id))
  const recent = (w: StatsWindow) => {
    const cutoff = iso(now - windows[w])
    return rows.filter(r => r.created_at >= cutoff)
  }
  const byModel = (r: RequestLog) => r.requested_model
  const byServer = (r: RequestLog) => r.upstream_name!
  const day = (r: RequestLog) => r.created_at.slice(0, 10)
  let nextId = 1

  return {
    listUpstreams: async () => structuredClone(servers),
    listModels: async () => servers.flatMap(s => s.models.map(m => ({
      ...m, upstream_id: s.id, upstream_name: s.name,
    }))),
    async createUpstream({ name, base_url, enabled = true, native_token_stream = false }) {
      if (servers.some(s => s.name === name)) throw new Error("Name already in use")
      const entry = {
        id: `added-${nextId++}`, name, base_url, enabled, native_token_stream,
        created_at: iso(now), has_api_key: false, models: [],
      }
      servers.push(entry)
      return structuredClone(entry)
    },
    async updateUpstream(id, patch) {
      const entry = server(id)
      if (servers.some(s => s.id !== id && s.name === patch.name)) throw new Error("Name already in use")
      const { name, base_url, enabled, native_token_stream } = { ...entry, ...patch }
      Object.assign(entry, { name, base_url, enabled, native_token_stream })
      return structuredClone(entry)
    },
    async deleteUpstream(id) {
      servers.splice(servers.indexOf(server(id)), 1)
    },
    checkHealth: async () => ({ ok: true, latency_ms: 12 }),
    async discover(id) {
      const { models } = server(id)
      const updated = models.map(m => m.model_id)
      if (!models.length) models.push(model(id, "demo-model", now))
      return { ok: true, updated, added: updated.length ? [] : ["demo-model"], removed: [] }
    },
    async patchModel(id, patch) {
      const entry = required(servers.flatMap(s => s.models).find(m => m.id === id))
      const next = { ...entry, ...patch }
      if (next.context_length && next.max_output_tokens && next.max_output_tokens > next.context_length) {
        throw new Error("Output limit exceeds the context window")
      }
      Object.assign(entry, next)
      return next
    },
    async listRequests(f) {
      const matches = rows.filter(r =>
        (!f.model || r.requested_model === f.model) && (!f.upstream_id || r.upstream_id === f.upstream_id) &&
        (!f.endpoint || r.endpoint === f.endpoint) && (!f.outcome || r.outcome === f.outcome) &&
        (f.stream === undefined || r.stream === f.stream) && (!f.modality || r.modality === f.modality))
      const start = Number(f.cursor ?? 0)
      const end = start + (f.limit ?? 50)
      return { items: matches.slice(start, end), next_cursor: end < matches.length ? String(end) : null }
    },
    getRequest: async id => required(rows.find(r => r.id === id)),
    summary: async w => totals(recent(w)),
    async series(w, by) {
      const width = windows[w] / (w === "1h" ? 60 : w === "24h" ? 24 : w === "7d" ? 28 : 30)
      const buckets = group(recent(w), r => iso(Math.floor(Date.parse(r.created_at) / width) * width))
      return buckets.reverse().flatMap(([bucket, entries]) =>
        group(entries, by === "model" ? byModel : byServer).map(([series_name, list]) => ({
          bucket, series_name, ...totals(list),
        })))
    },
    async usageOverview() {
      const sessions = new Set(rows.map(r => day(r) + r.client)).size
      return { ...totals(rows), sessions }
    },
    async usageDaily(days = 365) {
      const first = iso(now - (days - 1) * 24 * hour).slice(0, 10)
      return group(rows.filter(r => day(r) >= first), day).reverse().map(([day, list]) => {
        const { requests, errors, prompt_tokens, completion_tokens } = totals(list)
        return { day, requests, errors, prompt_tokens, completion_tokens, tokens: prompt_tokens + completion_tokens }
      })
    },
    usageModels: async () => group(rows, byModel).map(([model, list]) => ({ model, ...totals(list) })),
    usageUpstreams: async () => group(rows, byServer).map(([upstream, list]) => ({ upstream, ...totals(list) })),
    async usageErrors() {
      return group(rows.filter(r => r.outcome !== "ok"), r => r.outcome + ":" + r.requested_model)
        .map(([, list]) => ({
          outcome: list[0].outcome, model: list[0].requested_model, requests: list.length, last_at: list[0].created_at,
        })).sort((a, b) => b.requests - a.requests)
    },
    async live() {
      const current = Date.now()
      const items: LiveStream[] = []
      const finished: LiveStream[] = []
      let total = 0
      for (const [i, server] of servers.filter(s => s.enabled && s.models.length).entries()) {
        const elapsed = (Math.max(0, current - now) + 12000 + i * 7000) % 40000
        const start = current - elapsed
        const active = demoStream(server, start, elapsed, false)
        const previous = demoStream(server, start - 40000, 40000, true)
        items.push(active)
        finished.push(previous)
        if (i === 0) finished.push(demoStream(server, now - 2400, 800, true))
        for (const row of [active, previous]) {
          const end = row.finished_at_ms ?? current
          const cutoff = row.elapsed_ms - (end - (current - 1000))
          total += (row.output_tokens ?? 0) - outputAt(row, cutoff)
        }
      }
      const waiting = items.filter(i => i.phase === "waiting").length
      return {
        items, recent: finished.sort((a, b) => b.finished_at_ms! - a.finished_at_ms!).slice(0, 20),
        active_count: items.length, waiting_count: waiting, streaming_count: items.length - waiting,
        total_tokens_per_second: total,
        token_speed_status: "ready",
      }
    },
    async serverCache(w) {
      const entries = recent(w)
      return servers.filter(s => s.enabled).map(s => {
        const t = totals(entries.filter(r => r.upstream_id === s.id))
        return {
          upstream_id: s.id, upstream_name: s.name, status: t.requests ? "ok" : "collecting",
          queried_tokens: t.prompt_tokens || null, hit_tokens: t.cached_prompt_tokens, miss_tokens: t.uncached_prompt_tokens,
          hit_rate: t.prompt_tokens ? t.cached_prompt_tokens / t.prompt_tokens : null,
          window_seconds: windows[w] / 1000, observed_seconds: t.requests ? windows[w] / 1000 : 0,
          last_sample_at: iso(now), observed_from: iso(now - windows[w]), observed_to: iso(now), unmeasured_samples: 0,
        }
      })
    },
    async savings(w) {
      const entries = recent(w)
      const stats = {
        currency: "USD", requests: entries.length, configured_models: 0, priced_requests: 0,
        missing_token_requests: 0, estimated_token_requests: 0, unknown_cache_requests: 0,
        input_tokens: 0, cached_input_tokens: 0, output_tokens: 0, input_cost: 0, cached_input_cost: 0, output_cost: 0,
      }
      for (const s of servers) for (const m of s.models) {
        if (m.input_price_per_million == null || m.cached_input_price_per_million == null || m.output_price_per_million == null) continue
        const t = totals(entries.filter(r => r.upstream_id === s.id && r.requested_model === m.model_id))
        stats.configured_models++
        stats.priced_requests += t.requests
        stats.unknown_cache_requests += t.cache_unknown
        stats.input_tokens += t.uncached_prompt_tokens
        stats.cached_input_tokens += t.cached_prompt_tokens
        stats.output_tokens += t.completion_tokens
        stats.input_cost += t.uncached_prompt_tokens * m.input_price_per_million / 1e6
        stats.cached_input_cost += t.cached_prompt_tokens * m.cached_input_price_per_million / 1e6
        stats.output_cost += t.completion_tokens * m.output_price_per_million / 1e6
      }
      return {
        ...stats, unpriced_requests: entries.length - stats.priced_requests,
        total_cost: stats.input_cost + stats.cached_input_cost + stats.output_cost,
      }
    },
  }
}
