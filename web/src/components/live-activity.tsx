import { useEffect, useRef, useState, type CSSProperties } from "react"
import { useQuery } from "@tanstack/react-query"
import { Activity, Pause, Play, RefreshCw, Radio } from "lucide-react"
import { api, type LiveStream } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { RollingNumber } from "@/components/rolling-number"
import { StreamChoice, StreamInspector } from "@/components/stream-inspector"

export function LiveActivity() {
  const panel = useRef<HTMLElement>(null)
  const [paused, setPaused] = useState(false)
  const [visible, setVisible] = useState(true)
  const [foreground, setForeground] = useState(!document.hidden)
  const [selectedId, select] = useState<string | null>(null)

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
  const rows = [...(data?.items ?? []), ...(data?.recent ?? [])]
  const pinned = rows.find(item => item.id === selectedId)
  const selected = pinned ?? rows[0]
  const live = enabled && !query.isError
  const models = [...new Set(rows.map(item => item.model))]
  const speedStatus = data?.token_speed_status === "warming"
    ? "Measuring…"
    : data?.token_speed_status === "unavailable"
      ? "Token rate unavailable"
      : "Reported tokens in the last complete second, including finished requests"

  function style(item: LiveStream) {
    const color = ["var(--chart-2)", "var(--chart-1)", "var(--chart-4)"][models.indexOf(item.model) % 3]
    return { "--stream-color": color } as CSSProperties
  }

  function group(title: string, items: LiveStream[], first: boolean) {
    if (!items.length) return null
    return <div>
      <div className="flex h-9 items-center justify-between">
        <h2 className="stream-group">{title} <span>{items.length}</span></h2>
        {first && pinned && <Button className="px-2 text-xs text-muted-foreground" size="xs" variant="ghost"
          onClick={() => select(null)} aria-label="Follow live">
          <Radio /> Follow
        </Button>}
      </div>
      <ul className="space-y-1">
        {items.map(item => <li key={item.id} style={style(item)}>
          <StreamChoice item={item} selected={selected.id === item.id} onSelect={() => select(item.id)} />
        </li>)}
      </ul>
    </div>
  }

  return (
    <section ref={panel} aria-labelledby="live-heading" className="live-activity" data-motion={live}>
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 id="live-heading" className="text-2xl font-semibold tracking-tight">Live requests</h1>
          <span role="status" className={`flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${live && data?.active_count ? "bg-chart-2/10 text-chart-2" : "bg-muted text-muted-foreground"}`}>
            <span className="size-1.5 rounded-full bg-current" />
            {paused ? "Paused" : query.isError ? "Connection lost" : data ? `${data.active_count} active` : "Connecting…"}
          </span>
        </div>
        <div className="stream-controls flex flex-wrap items-center gap-3">
          {data && <div className="flex items-center gap-1 text-xs text-muted-foreground" title={speedStatus}>
            {data.total_tokens_per_second == null ? speedStatus : <>
              <span className="sr-only">Total speed </span>
              <span className="text-base font-semibold text-foreground">
                <RollingNumber value={data.total_tokens_per_second} animate={live} />
              </span> tok/s
            </>}
          </div>}
          <Button variant="outline" aria-pressed={paused} className="bg-card text-xs" onClick={() => setPaused(!paused)}
            aria-label={paused ? "Resume live view" : "Pause live view"}>
            {paused ? <Play /> : <Pause />} <span>{paused ? "Resume" : "Pause"}</span>
          </Button>
        </div>
      </header>
      {query.isError && <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-destructive/40 p-4 text-sm" role="alert">
        <p>Live updates are unavailable.{data ? " The last snapshot is frozen." : " Retrying automatically."}</p>
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}><RefreshCw /> Retry live updates</Button>
      </div>}
      {query.isPending && <Skeleton className="h-56 w-full" />}
      {data && !selected && <div className="flex flex-col items-center gap-2 rounded-xl border bg-card px-4 py-10 text-center">
        <Activity className="mb-1 size-6 text-muted-foreground" />
        <p className="font-medium">No streams yet</p>
        <p className="text-sm text-muted-foreground">Streaming requests will appear here. The last 20 stay available for replay.</p>
      </div>}
      {data && selected && <div className="stream-split" style={style(selected)}>
        <div className="stream-list">
          {group("Live streams", data.items, true)}
          {data.active_count > data.items.length && <p className="p-2 text-xs text-muted-foreground">
            Showing {data.items.length} of {data.active_count} active streams.
          </p>}
          {group("Recent requests", data.recent, !data.items.length)}
        </div>
        <StreamInspector key={selected.id} item={selected} onPin={() => select(selected.id)} />
      </div>}
    </section>
  )
}
