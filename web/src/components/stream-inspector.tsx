import { useEffect, useState } from "react"
import { CircleCheck, CircleX, Clock3, CodeXml, Pause, Play, Radio, TimerOff } from "lucide-react"
import type { LiveStream } from "@/lib/api"
import { ms } from "@/lib/format"
import { isActive, outputAt, outputColumns } from "@/lib/stream-history"
import { Button } from "@/components/ui/button"

const PHASES: Record<LiveStream["phase"], string> = {
  waiting: "Waiting for output", streaming: "Streaming", ok: "Completed", cancelled: "Cancelled",
  upstream_error: "Upstream error", client_error: "Client error", router_error: "Router error",
}

function stalled(item: LiveStream) {
  return item.phase === "streaming" && (item.idle_ms ?? 0) >= 3000
}

function status(item: LiveStream) {
  if (stalled(item)) {
    return { label: `No output for ${ms(item.idle_ms)}`, Icon: TimerOff, color: "text-chart-3" }
  }
  const label = PHASES[item.phase]
  switch (item.phase) {
    case "ok": return { label, Icon: CircleCheck, color: "text-chart-2" }
    case "streaming": return { label, Icon: Radio, color: "text-chart-2" }
    case "waiting": return { label, Icon: Clock3, color: "text-chart-3" }
    case "cancelled": return { label, Icon: CircleX, color: "text-muted-foreground" }
    default: return { label, Icon: CircleX, color: "text-destructive" }
  }
}

function rate(item: LiveStream) {
  return item.output_tokens != null
    ? { value: item.tokens_per_second, unit: "tok/s" }
    : { value: item.events_per_second, unit: "events/s" }
}

// Milliseconds distinguish consecutive completions of the same model.
const clock = new Intl.DateTimeFormat(undefined, {
  hour: "2-digit", minute: "2-digit", second: "2-digit", fractionalSecondDigits: 3, hourCycle: "h23",
})

export function StreamChoice({ item, selected, onSelect }: {
  item: LiveStream; selected: boolean; onSelect: () => void
}) {
  const { label, Icon, color } = status(item)
  const speed = rate(item)
  const bars = outputColumns(item, 12)
  const peak = Math.max(1, ...bars)
  const stamp = item.finished_at_ms == null ? "" : clock.format(item.finished_at_ms)
  const prefix = item.phase === "ok" ? stamp :
    item.phase === "streaming" && !stalled(item) && speed.value != null
      ? `${speed.value.toFixed(1)} ${speed.unit}` : label
  return (
    <button className="stream-choice" aria-pressed={selected} onClick={onSelect}
      title={`${item.model} · ${item.upstream} · ${label} · #${item.id.slice(0, 8)}`}>
      <span className="min-w-0">
        <span className="flex items-center gap-2 text-sm font-medium">
          <span className="size-1.5 shrink-0 rounded-full bg-current text-[var(--stream-color)]" />
          <span className="truncate">{item.model}</span>
        </span>
        <span className="mt-1 flex gap-1 text-xs text-muted-foreground tabular-nums">
          <span className="truncate">{prefix}</span>
          <span className="shrink-0">· {ms(item.elapsed_ms)}</span>
        </span>
      </span>
      {(item.phase === "streaming" && !stalled(item)) || item.phase === "ok" ? (
        <span className="stream-wave" aria-hidden="true">
          {bars.map((v, i) => <i key={i} style={{ height: `${Math.max(7, v / peak * 100)}%`, opacity: v ? .4 + i * .05 : .2 }} />)}
        </span>
      ) : <Icon className={`size-4 shrink-0 ${color}`} />}
    </button>
  )
}

const COLUMNS = 40
const LEVELS = 12

// A completed stream stays at its final frame until the user explicitly
// starts playback. Replay advances a local cursor, never a gateway request.
function useReplay(duration: number) {
  const [customSpeed, setSpeed] = useState<number | null>(null)
  const speed = customSpeed ?? (duration < 2000 ? 0.25 : 1)
  const [position, setPosition] = useState<number | null>(null)
  const [running, setRunning] = useState(false)
  const elapsed = position ?? duration
  const playing = running && elapsed < duration

  useEffect(() => {
    if (!playing) return
    let previous = performance.now()
    let frame: number
    function advance(now: number) {
      const delta = Math.max(0, now - previous) * speed
      previous = now
      setPosition(value => Math.min(duration, (value ?? 0) + delta))
      frame = requestAnimationFrame(advance)
    }
    frame = requestAnimationFrame(advance)
    return () => cancelAnimationFrame(frame)
  }, [playing, speed, duration])

  function toggle() {
    if (elapsed >= duration) setPosition(0)
    setRunning(!playing)
  }
  function seek(ms: number) {
    setRunning(false)
    setPosition(ms)
  }
  return { speed, setSpeed, playing, elapsed, toggle, seek }
}

export function StreamInspector({ item, onPin }: { item: LiveStream; onPin: () => void }) {
  const { Icon, label, color } = status(item)
  const active = isActive(item)
  const { points, unit } = item.history
  const duration = item.elapsed_ms
  const replay = useReplay(duration)
  const canReplay = !active && points.length > 0 && duration > 0
  const partial = replay.elapsed < duration
  const progress = partial ? replay.elapsed / duration : 1
  const bars = outputColumns(item, COLUMNS)
  const peak = Math.max(1, ...bars)
  const speed = rate(item)
  const events = unit === "events"
  const total = item.output_tokens ?? item.output_events
  const count = partial ? outputAt(item, replay.elapsed) : total
  const columnMs = duration / COLUMNS
  const tracingEvents = events && (partial || item.output_tokens == null)
  const route = item.endpoint === "chat" ? "/v1/chat/completions" : "/v1/responses"
  const columnUnit = columnMs < 1000 ? `${+columnMs.toFixed(3)} ms` : ms(columnMs)
  const legend = `${events ? "Events" : "Tokens"}${duration ? ` per ${columnUnit}` : ""}`
  const empty = item.phase === "waiting" ? "Waiting for the first output" : "No output events recorded"
  return (
    <div className="stream-detail">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-3">
          <span className="stream-glyph"><CodeXml className="size-5" /></span>
          <div className="min-w-0">
            <h2 className="truncate text-lg font-semibold tracking-tight" title={item.model}>{item.model}</h2>
            <p className="truncate font-mono text-xs text-muted-foreground" title={`${item.upstream} · ${route} · #${item.id}`}>
              {item.upstream} · <span className="max-sm:hidden">{route}</span><span className="sm:hidden">{item.endpoint}</span> · #{item.id.slice(0, 8)}
            </p>
          </div>
        </div>
        <span role="status" className={`flex items-center gap-1.5 text-xs font-medium ${color}`}>
          <Icon className="size-4" /> {label}
        </span>
      </div>
      <div className="stream-speed mt-6 mb-3 flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs text-muted-foreground">{item.output_tokens == null ? "Avg. event rate" : "Avg. decode speed"}</p>
          <p className="mt-1 flex items-baseline gap-1.5">
            <strong className="text-3xl font-semibold tracking-tight tabular-nums">{speed.value?.toFixed(1) ?? "—"}</strong>
            <span className="text-sm text-muted-foreground">{speed.unit}</span>
          </p>
        </div>
        {canReplay && <div className="flex items-center gap-2">
          <select className="h-9 rounded-md border bg-card px-1.5 text-xs font-medium focus-visible:outline-2"
            aria-label="Replay speed" value={replay.speed} onChange={e => { onPin(); replay.setSpeed(Number(e.target.value)) }}>
            {[0.1, 0.25, 0.5, 1, 2].map(speed => <option key={speed} value={speed}>{speed}×</option>)}
          </select>
          <Button variant="outline" className="w-24 text-xs" onClick={() => { onPin(); replay.toggle() }}>
            {replay.playing ? <Pause /> : <Play />}
            {replay.playing ? "Pause" : partial ? "Play" : "Replay"}
          </Button>
        </div>}
      </div>
      {points.length ? <>
        <div className="mb-2 flex flex-wrap justify-between gap-1 text-xs text-muted-foreground">
          <span title={events ? "One output event may contain multiple tokens." : "Token deltas reported by the upstream."}>{legend}</span>
          <span>{partial ? `${ms(replay.elapsed)} / ${ms(duration)}` : `Peak ${peak.toLocaleString()} ${unit}`}</span>
        </div>
        <div className="stream-plot">
          <div className="stream-matrix" role="img" aria-label={`${legend}, peak ${peak}, over ${ms(duration)}`}>
            {bars.map((v, i) => (
              <span key={i} className={i / COLUMNS > progress ? "opacity-20" : undefined}>
                <i style={{ height: `${v ? Math.max(1, Math.round(v / peak * LEVELS)) * 100 / LEVELS : 0}%` }} />
              </span>
            ))}
          </div>
          {partial && <div className="stream-cursor" style={{ left: `${progress * 100}%` }} />}
          {canReplay && <input type="range" min={0} max={duration} value={Math.round(replay.elapsed)}
            aria-label="Replay position" aria-valuetext={`${ms(replay.elapsed)} of ${ms(duration)}`}
            onChange={e => { onPin(); replay.seek(e.currentTarget.valueAsNumber) }} />}
        </div>
        <div className="mt-1.5 flex justify-between text-[11px] text-muted-foreground tabular-nums">
          {(duration < 4 ? [0, 1] : [0, .25, .5, .75, 1]).map(f =>
            <span key={f}>{f === 1 && active ? "Now" : ms(duration * f)}</span>)}
        </div>
      </> : <div className="flex min-h-32 flex-1 items-center justify-center rounded-lg bg-muted/40 text-sm text-muted-foreground">{empty}</div>}
      <dl className="mt-5 grid grid-cols-3 gap-2 border-t pt-4 text-xs text-muted-foreground">
        <div><dt>Output {tracingEvents ? "events" : "tokens"}</dt><dd>{count.toLocaleString()}</dd></div>
        <div><dt>First token</dt><dd>{ms(item.ttft_ms)}</dd></div>
        <div><dt>{active || partial ? "Elapsed" : "Duration"}</dt><dd>{ms(replay.elapsed)}</dd></div>
      </dl>
    </div>
  )
}
