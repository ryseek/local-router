import { useEffect, useRef, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Activity, Check, CirclePause, Play, RefreshCw, X } from "lucide-react"
import { api, type LiveStream } from "@/lib/api"
import { int, ms, tokPerSec } from "@/lib/format"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { RollingNumber } from "@/components/rolling-number"

const PHASES: Record<LiveStream["phase"], string> = {
  waiting: "Waiting for output",
  streaming: "Streaming",
  ok: "Completed",
  cancelled: "Cancelled",
  upstream_error: "Upstream error",
  client_error: "Client error",
  router_error: "Router error",
}

function StreamRow({ item }: { item: LiveStream }) {
  const hasTokens = item.output_tokens != null
  const rate = hasTokens ? item.tokens_per_second : item.events_per_second
  const active = item.phase === "waiting" || item.phase === "streaming"
  const flowing = item.phase === "streaming" && item.idle_ms != null && item.idle_ms < 1500
  const status = item.phase === "streaming" && item.idle_ms != null && item.idle_ms >= 3000
    ? `No output for ${ms(item.idle_ms)}`
    : PHASES[item.phase]

  return (
    <li className="live-stream-row grid items-center gap-4 py-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1.5fr)]">
      <div className="min-w-0">
        <p className="truncate text-sm font-medium" title={item.model}>{item.model}</p>
        <p className="mt-1 truncate text-xs text-muted-foreground" title={item.upstream}>
          {item.upstream} · {item.endpoint} · {item.id.slice(0, 8)}
        </p>
      </div>
      <div className="min-w-0">
        <div className="mb-2 flex items-center gap-2 text-xs">
          {active ? (
            <span className={`size-1.5 rounded-full ${item.phase === "waiting" ? "bg-chart-3" : "bg-chart-2"}`} />
          ) : item.phase === "ok" ? (
            <Check className="size-3 text-chart-2" />
          ) : (
            <X className="size-3 text-muted-foreground" />
          )}
          <span>{status}</span>
        </div>
        <div className="stream-track" data-phase={item.phase} aria-hidden="true">
          <span className="stream-track-origin" />
          {item.phase === "waiting" && <span className="stream-wait" />}
          {flowing && <span key={item.output_events} className="stream-packet" />}
          <span className="stream-track-destination" />
        </div>
      </div>
      <dl className="grid grid-cols-3 gap-3 text-xs sm:col-span-2 xl:col-span-1">
        <div>
          <dt className="text-muted-foreground">Elapsed</dt>
          <dd className="mt-1 font-medium tabular-nums">{ms(item.elapsed_ms)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">First token</dt>
          <dd className="mt-1 font-medium tabular-nums">{ms(item.ttft_ms)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">{hasTokens ? "Output tokens" : "Output events"}</dt>
          <dd className="mt-1 flex flex-wrap items-baseline gap-x-1 font-medium tabular-nums">
            {int(item.output_tokens ?? item.output_events)}
            {rate != null && (
              <span className="font-normal text-muted-foreground" title="Average since first generated output">
                · {hasTokens ? tokPerSec(rate) : `${rate.toFixed(1)} events/s`}
              </span>
            )}
          </dd>
        </div>
      </dl>
    </li>
  )
}

export function LiveActivity() {
  const panel = useRef<HTMLElement>(null)
  const [paused, setPaused] = useState(false)
  const [visible, setVisible] = useState(true)
  const [foreground, setForeground] = useState(!document.hidden)

  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting))
    if (panel.current) observer.observe(panel.current)
    const onVisibility = () => setForeground(!document.hidden)
    document.addEventListener("visibilitychange", onVisibility)
    return () => {
      observer.disconnect()
      document.removeEventListener("visibilitychange", onVisibility)
    }
  }, [])

  const enabled = !paused && visible && foreground
  const query = useQuery({
    queryKey: ["stats", "live"],
    queryFn: ({ signal }) => api.live(signal),
    enabled,
    refetchInterval: enabled ? 1000 : false,
    staleTime: 0,
    retry: false,
  })
  const data = query.data
  const rows = [...(data?.items ?? []), ...(data?.recent.slice(0, 3) ?? [])]
  const status = paused ? "Paused" : query.isError ? "Connection lost" : query.isPending ? "Connecting…" : "Updates every second"
  const speedStatus = data?.token_speed_status === "warming"
    ? "Measuring the first full second"
    : data?.token_speed_status === "unavailable"
      ? "Live token usage is unavailable for part of this interval"
      : "Combined reported output in the last complete second, including requests that finished"

  return (
    <section
      ref={panel}
      aria-labelledby="live-heading"
      className="live-activity rounded-xl border bg-card px-4 sm:px-6"
      data-motion={enabled && !query.isError}
    >
      <header className="flex flex-wrap items-center justify-between gap-3 py-5">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          <h2 id="live-heading" className="flex items-center gap-2 font-semibold">
            <Activity className="size-4 text-chart-2" /> Live streams
          </h2>
          {data && (
            <dl className="flex flex-wrap items-center gap-x-6 gap-y-2">
              <div className="flex items-baseline gap-2" title={speedStatus}>
                <dt className="text-xs text-muted-foreground">Total speed</dt>
                <dd className="flex items-baseline gap-1 text-lg font-medium tabular-nums">
                  {data.total_tokens_per_second != null
                    ? <RollingNumber value={data.total_tokens_per_second} animate={enabled && !query.isError} />
                    : <span aria-label={speedStatus}>—</span>}
                  <span className="text-xs font-normal text-muted-foreground">t/s</span>
                </dd>
                {data.total_tokens_per_second == null && (
                  <span className="text-xs text-muted-foreground">{data.token_speed_status === "warming" ? "Measuring…" : "Usage unavailable"}</span>
                )}
              </div>
              <div className="flex items-baseline gap-2" title="Requests in flight, including those waiting for output">
                <dt className="text-xs text-muted-foreground">Active connections</dt>
                <dd className="text-lg font-medium tabular-nums"><RollingNumber value={data.active_count} animate={enabled && !query.isError} /></dd>
              </div>
            </dl>
          )}
        </div>
        <div className="flex items-center gap-3">
          <span className="text-xs text-muted-foreground" role="status">{status}</span>
          <Button variant="ghost" size="sm" onClick={() => setPaused(!paused)} aria-pressed={paused}>
            {paused ? <Play className="size-3.5" /> : <CirclePause className="size-3.5" />}
            {paused ? "Resume live view" : "Pause live view"}
          </Button>
        </div>
      </header>

      {query.isError && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t py-3 text-sm" role="alert">
          <p>Live updates are unavailable.{data ? " The last snapshot is frozen." : " Retrying automatically."}</p>
          <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
            <RefreshCw className="size-3.5" /> Retry live updates
          </Button>
        </div>
      )}
      {query.isPending && <Skeleton className="mb-5 h-16 w-full" />}
      {data && rows.length === 0 && (
        <div className="border-t py-5">
          <p className="text-sm">No streams in flight</p>
          <p className="mt-1 text-xs text-muted-foreground">Streaming requests appear here automatically, from waiting for output to completion.</p>
        </div>
      )}
      {rows.length > 0 && (
        <>
          <ul className="max-h-96 divide-y overflow-y-auto border-t" aria-label="Current and recently finished streams" tabIndex={0}>
            {rows.map((item) => <StreamRow key={item.id} item={item} />)}
          </ul>
          {data && data.active_count > data.items.length && (
            <p className="pb-3 text-xs text-muted-foreground">Showing {data.items.length} of {data.active_count} active streams.</p>
          )}
          <p className="border-t py-3 text-xs leading-relaxed text-muted-foreground">
            Token counts come from the upstream. When unavailable, output events count text, reasoning, or tool-call updates.
            {" "}Motion follows received output. Recent completions stay for up to 15 seconds.
          </p>
        </>
      )}
    </section>
  )
}
