import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { renderToStaticMarkup } from "react-dom/server"
import { MemoryRouter } from "react-router"
import { describe, expect, it, vi } from "vitest"
import { createDemoApi } from "@/lib/demo"
import type { ServerCacheStats } from "@/lib/api"
import Dashboard from "./Dashboard"

vi.mock("@/components/live-activity", () => ({ LiveActivity: () => null }))

const demo = createDemoApi(Date.parse("2026-03-04T15:00:00Z"))

async function renderDashboard(servers: ServerCacheStats[]) {
  const client = new QueryClient()
  client.setQueryData(["stats", "summary", "24h"], {
    ...await demo.summary("24h"),
    prompt_tokens: 810, completion_tokens: 67, reasoning_tokens: 10,
    cached_prompt_tokens: 500, uncached_prompt_tokens: 100,
  })
  client.setQueryData(["stats", "server-cache", "24h"], servers)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}><MemoryRouter><Dashboard /></MemoryRouter></QueryClientProvider>,
  )
}

describe("dashboard overview", () => {
  it("counts all input and output once even with partial cache reporting and reasoning", async () => {
    const html = await renderDashboard([])
    expect(html).toContain("Total tokens")
    expect(html).toContain(">877<")
    expect(html).toContain("810 in")
    expect(html).toContain("67 out")
    expect(html).toContain("83.3%")
    expect(html).not.toContain("Server prefix cache")
  })

  it("hides empty upstreams and keeps measured 0% hit rates", async () => {
    const [base] = await demo.serverCache("24h")
    const idle = { ...base, upstream_name: "Idle", queried_tokens: 0, hit_tokens: 0, miss_tokens: 0, hit_rate: null }
    const missing = { ...idle, upstream_id: "missing", upstream_name: "Unsupported", status: "unsupported", queried_tokens: null }
    expect(await renderDashboard([idle, missing])).not.toContain("Server prefix cache")

    const misses = { ...idle, upstream_id: "misses", upstream_name: "All misses", queried_tokens: 21, miss_tokens: 21, hit_rate: 0 }
    const html = await renderDashboard([idle, missing, misses])
    expect(html).toContain("Server cache for All misses")
    expect(html).toContain(">0.0%<")
    expect(html).not.toContain("Server cache for Idle")
    expect(html).not.toContain("Server cache for Unsupported")
  })
})
