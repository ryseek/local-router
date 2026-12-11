import type { ModelOut, RequestLog, StatsSummary, StatsWindow, UpstreamOut } from "./api"

export const hour = 3_600_000
export const windows: Record<StatsWindow, number> = { "1h": hour, "24h": 24 * hour, "7d": 168 * hour, "30d": 720 * hour }
export const iso = (ms: number) => new Date(ms).toISOString()

export function model(id: string, model_id: string, now: number): ModelOut {
  return {
    id, model_id, context_length: 131072, max_output_tokens: 16384, supports_tools: true,
    supports_vision: model_id.includes("VL"), reasoning_levels: ["low", "medium", "high"],
    input_price_per_million: 1.5, cached_input_price_per_million: 0.15,
    output_price_per_million: 6, discovered_at: iso(now),
  }
}

export function catalog(now: number): UpstreamOut[] {
  return [
    { name: "workstation", models: ["Qwen3-Coder-30B", "Qwen3-VL-8B"] },
    { name: "mini", models: ["Gemma-3-12B"] },
  ].map(({ name, models }) => ({
    id: name, name, base_url: `http://${name}.example:8000`, has_api_key: false,
    enabled: true, native_token_stream: false, created_at: iso(now - 365 * 24 * hour),
    models: models.map((name, i) => model(name, name, now - (i + 1) * 24 * hour)),
  }))
}

// A repeatable, newest-first history shared by the log, charts and usage totals.
export function history(now: number, servers: UpstreamOut[]) {
  let seed = 41
  function random() {
    seed = (seed * 1664525 + 1013904223) >>> 0
    return seed / 2 ** 32
  }
  const rows: RequestLog[] = []
  const start = Date.parse(iso(now).slice(0, 10))
  for (let day = 0; day < 365; day++) {
    if (day > 5 && random() < 0.17) continue
    const end = day ? start - (day - 1) * 24 * hour : now
    const span = day ? 24 * hour : now - start
    const count = day < 2 ? Math.ceil(span / hour * 18) : 8 + Math.floor(random() * 110)
    for (let j = 0; j < count; j++) {
      const t = end - (j + random()) * span / count
      const server = servers[random() < 0.75 ? 0 : 1]
      const m = server.models[random() < 0.65 ? 0 : server.models.length - 1]
      const roll = random()
      const outcome = roll < 0.012 ? "upstream_error" : roll < 0.019 ? "client_error" :
        roll < 0.021 ? "router_error" : roll < 0.048 ? "cancelled" : "ok"
      const error = {
        ok: null, cancelled: null, upstream_error: "Server busy",
        client_error: "Invalid input", router_error: "Connection failed",
      }[outcome]
      const failed = error !== null
      const stream = random() < 0.9
      const prompt = failed ? 0 : Math.round(500 + random() ** 2 * 58000)
      const cached = random() < 0.82 ? Math.floor(prompt * (0.6 + random() * 0.39)) : 0
      const output = failed ? 0 : Math.round(24 + random() ** 2 * 1800)
      const rate = (server.id === "mini" ? 34 : m.supports_vision ? 110 : 73) * (0.8 + random() * 0.4)
      const first = Math.round(80 + (prompt - cached) / (rate * 0.08) + random() * 200)
      const measured = stream && !failed
      rows.push({
        id: `sample-${rows.length}`, created_at: iso(t), requested_model: m.model_id,
        upstream_id: server.id, upstream_name: server.name, stream, outcome,
        endpoint: random() < 0.65 ? "chat" : "responses",
        modality: m.supports_vision && random() < 0.7 ? "image" : "text",
        status_code: { ok: 200, client_error: 400, upstream_error: 503, router_error: 502, cancelled: 499 }[outcome],
        error,
        prompt_tokens: prompt, cached_prompt_tokens: failed ? null : cached,
        uncached_prompt_tokens: failed ? null : prompt - cached, completion_tokens: output,
        reasoning_tokens: Math.floor(output / 4), reasoning_effort: "medium",
        token_source: failed ? "none" : "upstream", ttft_ms: measured ? first : null,
        duration_ms: failed ? 120 : first + Math.round(1000 * (output - 1) / rate),
        prefill_tps: measured ? 1000 * prompt / first : null,
        uncached_prefill_tps: measured ? 1000 * (prompt - cached) / first : null,
        decode_tps: measured ? rate : null, client: random() < 0.6 ? "editor" : "openai-python",
      })
    }
  }
  return rows
}

export function group(rows: RequestLog[], key: (r: RequestLog) => string) {
  const groups = new Map<string, RequestLog[]>()
  for (const row of rows) {
    const k = key(row)
    if (!groups.has(k)) groups.set(k, [])
    groups.get(k)!.push(row)
  }
  return [...groups]
}

export function totals(rows: RequestLog[]) {
  const sum = (get: (r: RequestLog) => number | null) => rows.reduce((n, r) => n + (get(r) ?? 0), 0)
  const values = (get: (r: RequestLog) => number | null) => rows.map(get).filter(v => v != null)
  const mean = (v: number[]) => v.length ? v.reduce((a, b) => a + b) / v.length : null
  const percentile = (v: number[], p: number) => v.sort((a, b) => a - b)[Math.floor(v.length * p)] ?? null
  const prefill = values(r => r.prefill_tps)
  const fresh = values(r => r.uncached_prefill_tps)
  const weight = sum(r => r.decode_tps == null ? 0 : r.completion_tokens)
  const summary: StatsSummary = {
    requests: rows.length, ok: sum(r => Number(r.outcome === "ok")),
    errors: sum(r => Number(r.outcome.endsWith("_error"))),
    cancelled: sum(r => Number(r.outcome === "cancelled")),
    prompt_tokens: sum(r => r.prompt_tokens), completion_tokens: sum(r => r.completion_tokens),
    reasoning_tokens: sum(r => r.reasoning_tokens), cached_prompt_tokens: sum(r => r.cached_prompt_tokens),
    uncached_prompt_tokens: sum(r => r.uncached_prompt_tokens),
    cache_hits: sum(r => Number((r.cached_prompt_tokens ?? 0) > 0)),
    cache_misses: sum(r => Number(r.cached_prompt_tokens === 0)),
    cache_unknown: sum(r => Number(r.cached_prompt_tokens == null)),
    prefill_tps_p50: percentile(prefill, 0.5), prefill_tps_avg: mean(prefill),
    uncached_prefill_tps_p50: percentile(fresh, 0.5), uncached_prefill_tps_avg: mean(fresh),
    decode_tps_avg: mean(values(r => r.decode_tps)),
    ttft_p95_ms: percentile(values(r => r.ttft_ms), 0.95),
    ttft_p50_ms: percentile(values(r => r.ttft_ms), 0.5),
    duration_p95_ms: percentile(values(r => r.duration_ms), 0.95),
  }
  return {
    ...summary,
    decode_tps_weighted: weight ? sum(r => (r.decode_tps ?? 0) * (r.completion_tokens ?? 0)) / weight : null,
  }
}
