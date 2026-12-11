import { describe, expect, it } from "vitest"
import { createDemoApi } from "./demo"

const now = Date.parse("2026-03-04T15:00:00Z")

describe("static demo", () => {
  it("uses the same traffic for each chart, daily totals and usage breakdown", async () => {
    const api = createDemoApi(now)
    const overview = await api.usageOverview()
    for (const list of [await api.usageModels(), await api.usageDaily(), await api.usageUpstreams()]) {
      expect(list.reduce((n, item) => n + item.requests, 0)).toBe(overview.requests)
      expect(list.reduce((n, item) => n + item.prompt_tokens, 0)).toBe(overview.prompt_tokens)
    }
    for (const w of ["1h", "24h", "7d", "30d"] as const) {
      const summary = await api.summary(w)
      expect(summary.requests).toBeGreaterThan(0)
      for (const by of ["upstream", "model"] as const) {
        const series = await api.series(w, by)
        expect(series.reduce((n, item) => n + item.requests, 0)).toBe(summary.requests)
      }
    }
  })

  it("paginates filtered results without duplicates", async () => {
    const api = createDemoApi(now)
    const filter = { limit: 25, modality: "image", stream: false } as const
    const a = await api.listRequests(filter)
    const b = await api.listRequests({ ...filter, cursor: a.next_cursor! })
    const rows = [...a.items, ...b.items]
    expect(new Set(rows.map(r => r.id)).size).toBe(50)
    expect(rows.every(r => !r.stream && r.modality === "image")).toBe(true)
  })

  it("simulates discovery, editing and deletion only in memory", async () => {
    const api = createDemoApi(now)
    const before = await api.savings("24h")
    const item = await api.createUpstream({ name: "test", base_url: "http://test.example", api_key: "ignored" })
    expect(item).not.toHaveProperty("api_key")
    expect((await api.discover(item.id)).added).toEqual(["demo-model"])
    expect((await api.listModels()).some(m => m.model_id === "demo-model")).toBe(true)
    const first = (await api.listModels())[0]
    await api.patchModel(first.id, { output_price_per_million: 0 })
    expect((await api.savings("24h")).total_cost).toBeLessThan(before.total_cost)
    await api.deleteUpstream(item.id)
    expect(await api.listModels()).toHaveLength(3)
    expect(await createDemoApi(now).savings("24h")).toEqual(before)
  })
})
