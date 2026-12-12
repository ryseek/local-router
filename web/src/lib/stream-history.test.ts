import { describe, expect, it } from "vitest"
import type { LiveStream } from "./api"
import { createDemoApi } from "./demo"
import { outputAt, outputColumns } from "./stream-history"

const fast: LiveStream = {
  id: "fast", model: "m", upstream: "u", endpoint: "chat", phase: "ok",
  elapsed_ms: 800, ttft_ms: 80, finished_at_ms: 1000, output_tokens: 181, output_events: 3,
  tokens_per_second: 250, events_per_second: null, response_bytes: 0, idle_ms: 0,
  history: { unit: "tokens", points: [[80, 1], [190, 33], [800, 181]] },
}

describe("stream history", () => {
  it("preserves the wait, a gap and a final sample on the right boundary", () => {
    expect(outputColumns(fast, 8)).toEqual([1, 32, 0, 0, 0, 0, 0, 148])
    expect(outputColumns(fast, 40).slice(0, 5)).toEqual([0, 0, 0, 0, 1])
    expect(outputAt(fast, 79)).toBe(0)
    expect(outputAt(fast, 80)).toBe(1)
    expect(outputAt(fast, 799)).toBe(33)
    expect(outputAt(fast, 800)).toBe(181)
  })

  it("does not turn a final-only usage report into a token trace", () => {
    const row: LiveStream = { ...fast, history: { unit: "events", points: [[80, 1], [190, 2], [799, 3]] } }
    expect(outputColumns(row, 2)).toEqual([2, 1])
    expect(outputAt(row, 800)).toBe(3)
  })

  it("handles a stream shorter than the clock resolution and empty traces", () => {
    expect(outputColumns({ ...fast, elapsed_ms: 0, history: { unit: "tokens", points: [[0, 3]] } }, 2)).toEqual([3, 0])
    expect(outputColumns({ ...fast, history: { unit: "events", points: [] } }, 2)).toEqual([0, 0])
  })

  it("includes a replayable subsecond completion in the offline demo", async () => {
    const api = createDemoApi()
    const { items, recent } = await api.live()
    const short = recent.find(r => r.elapsed_ms < 1000)!
    expect(short.phase).toBe("ok")
    expect(outputAt(short, short.elapsed_ms)).toBe(short.output_tokens)
    for (const stream of [...items, ...recent]) {
      expect(outputColumns(stream, 40).reduce((a, b) => a + b, 0)).toBe(stream.output_tokens)
    }
    expect((await api.live()).recent).toContainEqual(short)
  })
})
