import type { LiveStream } from "./api"

export function isActive(item: LiveStream) {
  return item.phase === "waiting" || item.phase === "streaming"
}

// Each column covers an equal portion of the request, including the initial
// wait and any gaps. Use only observed deltas, even when a chunk was delayed.
export function outputColumns(item: LiveStream, columns: number) {
  const counts = Array<number>(columns).fill(0)
  let previous = 0
  for (const [time, count] of item.history.points) {
    const column = Math.floor(time * columns / Math.max(1, item.elapsed_ms))
    counts[Math.min(column, columns - 1)] += count - previous
    previous = count
  }
  return counts
}

export function outputAt(item: LiveStream, elapsedMs: number) {
  return item.history.points.findLast(([time]) => time <= elapsedMs)?.[1] ?? 0
}
