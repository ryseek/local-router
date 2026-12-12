import { useState, type ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "react-router"
import { ArrowDownUp, ArrowUpRight, Gauge, Layers, RefreshCw, Timer, type LucideIcon } from "lucide-react"
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { api, type SeriesItem, type StatsWindow } from "@/lib/api"
import { int, ms, tokPerSec } from "@/lib/format"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { ServerCache } from "@/components/server-cache"
import { Savings } from "@/components/savings"
import { LiveActivity } from "@/components/live-activity"
import { Skeleton } from "@/components/ui/skeleton"

const WINDOWS: StatsWindow[] = ["1h", "24h", "7d", "30d"]
const PALETTE = ["var(--chart-2)", "var(--chart-3)", "var(--chart-1)", "var(--chart-4)", "var(--chart-5)"]
type ChartRow = Record<string, string | number | null>
type Metric = "requests" | "prefill_tps_p50" | "uncached_prefill_tps_p50" | "decode_tps_avg" | "ttft_p95_ms"

function pivotSeries(items: SeriesItem[], metric: Metric) {
  const buckets = new Map<string, ChartRow>()
  const names = [...new Set(items.map((item) => item.series_name))].sort()
  for (const item of items) {
    // Prefix keys to keep arbitrary upstream/model names separate from the axis key.
    const row = buckets.get(item.bucket) ?? { bucket: item.bucket }
    row[`series:${item.series_name}`] = item[metric]
    buckets.set(item.bucket, row)
  }
  return { rows: [...buckets.values()].sort((a, b) => String(a.bucket).localeCompare(String(b.bucket))), names }
}

const tooltipStyle = { background: "var(--popover)", border: "1px solid var(--border)", borderRadius: "var(--radius)", color: "var(--popover-foreground)", fontSize: 12 }

function Trend({ items, metric, window, empty }: { items: SeriesItem[]; metric: Metric; window: StatsWindow; empty: string }) {
  const { rows, names } = pivotSeries(items, metric)
  if (!items.some((item) => item[metric] != null)) return <div className="flex h-52 items-center justify-center px-6 text-center text-sm text-muted-foreground">{empty}</div>
  const format = metric === "requests" ? int : metric === "ttft_p95_ms" ? ms : tokPerSec
  const axes = <>
    <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
    <XAxis dataKey="bucket" minTickGap={32} tickMargin={10} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} axisLine={false} tickLine={false}
      tickFormatter={(value: string) => new Date(value).toLocaleString(undefined, window === "7d" || window === "30d" ? { month: "short", day: "numeric" } : { hour: "2-digit", minute: "2-digit" })} />
    <YAxis width={metric === "ttft_p95_ms" ? 68 : 54} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} axisLine={false} tickLine={false} allowDecimals={metric !== "requests"} tickFormatter={(value: number) => metric === "ttft_p95_ms" ? ms(value) : int(value)} />
    <Tooltip contentStyle={tooltipStyle} labelFormatter={(value) => new Date(String(value)).toLocaleString()} formatter={(value, name) => [format(Number(value)), String(name)]} />
    <Legend wrapperStyle={{ fontSize: 12, paddingTop: 16, overflowWrap: "anywhere" }} />
  </>
  return <div className="h-60 min-w-0" role="img" aria-label={`${metric === "requests" ? "Request volume" : metric.replaceAll("_", " ")} over time for ${names.join(", ")}`}>
    <ResponsiveContainer width="100%" height="100%">
      {metric === "requests" ? <BarChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 4 }}>{axes}{names.map((name, i) => <Bar key={name} name={name} dataKey={`series:${name}`} stackId="requests" fill={PALETTE[i % PALETTE.length]} maxBarSize={20} isAnimationActive={false} />)}</BarChart>
        : <LineChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 4 }}>{axes}{names.map((name, i) => <Line key={name} name={name} dataKey={`series:${name}`} stroke={PALETTE[i % PALETTE.length]} strokeWidth={2} dot={{ r: 3, strokeWidth: 0 }} activeDot={{ r: 5 }} connectNulls={false} isAnimationActive={false} />)}</LineChart>}
    </ResponsiveContainer>
  </div>
}

function Stat({ icon: Icon, label, value, detail }: { icon: LucideIcon; label: string; value: ReactNode; detail: ReactNode }) {
  return <div className="min-w-0 bg-card px-3 py-4 sm:px-5 sm:py-5">
    <dt className="flex items-center gap-2 text-xs font-medium text-muted-foreground"><Icon className="size-4 max-sm:hidden" />{label}</dt>
    <dd className="mt-2 text-xl font-semibold tracking-tight tabular-nums sm:text-2xl">{value}</dd>
    <dd className="mt-1 text-xs text-muted-foreground">{detail}</dd>
  </div>
}

export default function Dashboard() {
  const [window, setWindow] = useState<StatsWindow>("24h")
  const [by, setBy] = useState<"model" | "upstream">("model")
  const [prefill, setPrefill] = useState<"uncached_prefill_tps_p50" | "prefill_tps_p50">("uncached_prefill_tps_p50")
  const summaryQ = useQuery({ queryKey: ["stats", "summary", window], queryFn: () => api.summary(window), refetchInterval: 10_000 })
  const seriesQ = useQuery({ queryKey: ["stats", "series", window, by], queryFn: () => api.series(window, by), refetchInterval: 10_000 })
  const s = summaryQ.data
  const items = seriesQ.data ?? []
  const failed = summaryQ.isError || seriesQ.isError
  const totalTokens = s && s.prompt_tokens + s.completion_tokens
  const known = s ? s.cache_hits + s.cache_misses : 0
  const knownTokens = s ? s.cached_prompt_tokens + s.uncached_prompt_tokens : 0
  const reuse = s && knownTokens > 0 ? s.cached_prompt_tokens / knownTokens * 100 : null
  const loading = <Skeleton className="h-8 w-24" />
  const refresh = () => { void summaryQ.refetch(); void seriesQ.refetch() }

  return <div className="mx-auto flex max-w-screen-2xl flex-col gap-6">
    <LiveActivity />

    <header className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-semibold tracking-tight">Overview</h2>
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex rounded-lg bg-muted p-1" role="group" aria-label="Time window">
          {WINDOWS.map((value) => <Button key={value} size="sm" variant="ghost" aria-pressed={window === value} className={`h-7 px-2 text-xs sm:px-3 ${window === value ? "bg-card shadow-sm dark:bg-accent" : "text-muted-foreground"}`} onClick={() => setWindow(value)}>{value}</Button>)}
        </div>
      </div>
    </header>

    {failed && <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/40 p-4 text-sm">
      <p>Couldn’t refresh telemetry. {s ? "Showing the last available data." : (summaryQ.error ?? seriesQ.error)?.message}</p>
      <Button variant="outline" size="sm" onClick={refresh}><RefreshCw className="size-4" /> Retry</Button>
    </div>}

    <dl className="-mt-2 grid grid-cols-2 gap-px overflow-hidden rounded-xl border bg-border md:grid-cols-4">
      <Stat icon={Layers} label="Requests" value={s ? int(s.requests) : summaryQ.isPending ? loading : "—"}
        detail={s?.requests ? `${int(s.errors)} errors · ${(s.errors / s.requests * 100).toFixed(1)}%` : "Across all upstreams"} />
      <Stat icon={Gauge} label="Decode speed" value={s ? tokPerSec(s.decode_tps_avg) : summaryQ.isPending ? loading : "—"} detail="Average per stream" />
      <Stat icon={Timer} label="First token · p95" value={s ? ms(s.ttft_p95_ms) : summaryQ.isPending ? loading : "—"} detail={`Median ${ms(s?.ttft_p50_ms)}`} />
      <Stat icon={ArrowDownUp} label="Total tokens"
        value={totalTokens != null ? <span title={`${totalTokens.toLocaleString()} tokens`}>{int(totalTokens)}</span> : summaryQ.isPending ? loading : "—"}
        detail={s && <span className="flex flex-wrap gap-x-2 tabular-nums lg:gap-x-3">
          <span title={`${s.prompt_tokens.toLocaleString()} input tokens`}>{int(s.prompt_tokens)} in</span>
          <span title={`${s.completion_tokens.toLocaleString()} output tokens`}>{int(s.completion_tokens)} out</span>
        </span>} />
    </dl>

    {s?.requests === 0 && <div className="rounded-xl border border-dashed p-6">
      <h2 className="font-medium">No request history in this window</h2>
      <p className="mt-1 text-sm text-muted-foreground">Requests appear in these charts after they finish. Send a request to <code>/v1</code> or choose a wider time window.</p>
      <Link to="/upstreams" className="mt-3 inline-flex items-center gap-1 text-sm underline underline-offset-4">Manage upstreams <ArrowUpRight className="size-4" /></Link>
    </div>}

    <section className="grid gap-5 xl:grid-cols-2" aria-label="Prefill and cache efficiency">
      <Card className="gap-4 shadow-none">
        <CardHeader className="flex flex-wrap items-start justify-between gap-3">
          <div><CardTitle>{prefill === "uncached_prefill_tps_p50" ? "Uncached prefill estimate" : "Prompt throughput · includes cache"}</CardTitle><CardDescription className="mt-1">{prefill === "uncached_prefill_tps_p50" ? "Median per interval · fresh prompt work" : "Median per interval · total prompt tokens including reuse"}</CardDescription></div>
          <div className="flex rounded-md bg-muted p-1" aria-label="Prefill measurement">
            <Button size="sm" variant="ghost" aria-pressed={prefill === "uncached_prefill_tps_p50"} className={prefill === "uncached_prefill_tps_p50" ? "bg-background" : "text-muted-foreground"} onClick={() => setPrefill("uncached_prefill_tps_p50")}>Uncached</Button>
            <Button size="sm" variant="ghost" aria-pressed={prefill === "prefill_tps_p50"} className={prefill === "prefill_tps_p50" ? "bg-background" : "text-muted-foreground"} onClick={() => setPrefill("prefill_tps_p50")}>Includes cache</Button>
          </div>
        </CardHeader>
        <CardContent>
          <p className="mb-3 text-sm text-muted-foreground">Median <strong className="ml-1 font-medium text-foreground">{tokPerSec(s?.[prefill])}</strong></p>
          {seriesQ.isPending ? <Skeleton className="h-60 w-full" /> : <Trend items={items} metric={prefill} window={window} empty={prefill === "uncached_prefill_tps_p50" ? "No uncached prefill samples. Use Includes cache for total prompt throughput." : "Prompt throughput appears after a streaming request produces output."} />}
          <p className="mt-4 border-t pt-3 text-xs leading-relaxed text-muted-foreground">{prefill === "uncached_prefill_tps_p50" ? "Median of uncached tokens ÷ time to first token. Includes queueing and network time." : "Median of total prompt tokens ÷ time to first token, including cached tokens. This measures prompt throughput; cache reuse can increase it substantially."}</p>
        </CardContent>
      </Card>
      <Card className="gap-4 shadow-none">
        <CardHeader><CardTitle>Per-request prompt cache</CardTitle><CardDescription>Cache usage reported with requests through this router.</CardDescription></CardHeader>
        <CardContent className="flex flex-1 flex-col gap-5">
          {s && s.requests > 0 && known === 0 && (
            <div className="border-b pb-4">
              <p className="text-sm font-medium">Cache reporting unavailable</p>
              <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                No requests in this window report cached token counts. For vLLM, add
                <code className="my-2 block break-all">--enable-prompt-tokens-details</code>
                to the existing server launch settings, then restart it. New requests can report cache usage; older records stay unknown.
              </p>
            </div>
          )}
          {s && known > 0 && s.cache_unknown > 0 && (
            <p className="text-xs text-muted-foreground">Partial reporting: {int(s.cache_unknown)} requests have unknown cache usage and are excluded from token reuse.</p>
          )}
          <div className="flex items-baseline justify-between gap-2"><span className="text-sm text-muted-foreground">Token reuse</span><strong className="text-3xl font-semibold tracking-tight tabular-nums">{reuse == null ? "—" : `${reuse.toFixed(1)}%`}</strong></div>
          <div className="flex h-3 overflow-hidden rounded-sm bg-muted" role="img" aria-label={reuse == null ? "Cache token reuse unknown" : `${reuse.toFixed(1)} percent of reported prompt tokens reused`}>
            {reuse != null && <><div style={{ width: `${reuse}%`, background: "var(--chart-2)" }} /><div className="flex-1" style={{ background: "var(--chart-3)" }} /></>}
          </div>
          <dl className="grid grid-cols-2 gap-4 text-sm">
            <div><dt className="flex items-center gap-2 text-muted-foreground"><span className="size-2 rounded-full bg-chart-2" />Cache hit tokens</dt><dd className="mt-1 text-xl font-medium tabular-nums">{known ? int(s?.cached_prompt_tokens) : "—"}</dd></div>
            <div><dt className="flex items-center gap-2 text-muted-foreground"><span className="size-2 rounded-full bg-chart-3" />Cache miss tokens</dt><dd className="mt-1 text-xl font-medium tabular-nums">{known ? int(s?.uncached_prompt_tokens) : "—"}</dd></div>
          </dl>
          <dl className="grid grid-cols-3 gap-2 border-y py-4 text-sm">
            <div><dt className="text-muted-foreground">Hit requests</dt><dd className="mt-1 font-semibold tabular-nums">{s ? int(s.cache_hits) : "—"}</dd></div>
            <div><dt className="text-muted-foreground">Miss requests</dt><dd className="mt-1 font-semibold tabular-nums">{s ? int(s.cache_misses) : "—"}</dd></div>
            <div><dt className="text-muted-foreground">Unknown</dt><dd className="mt-1 font-semibold tabular-nums">{s ? int(s.cache_unknown) : "—"}</dd></div>
          </dl>
          {known > 0 && <p className="mt-auto text-xs leading-relaxed text-muted-foreground">
            {int(known)} of {int(s?.requests)} requests report cache usage. A hit means at least one prompt token was reused. Misses report zero.
          </p>}
        </CardContent>
      </Card>
    </section>

    <Savings window={window} />

    <ServerCache window={window} />

    <section aria-labelledby="traffic-heading" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="traffic-heading" className="text-lg font-semibold tracking-tight">Traffic & latency</h2>
          {s && <p className="mt-1 text-xs text-muted-foreground">
            {int(s.ok)} completed · {int(s.cancelled)} cancelled · {int(s.reasoning_tokens)} reasoning tokens
          </p>}
        </div>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-2 text-sm text-muted-foreground">Group by<select value={by} onChange={(event) => setBy(event.target.value as typeof by)} className="min-h-9 rounded-md border bg-background px-2 text-foreground focus-visible:outline-2 focus-visible:outline-ring"><option value="model">Model</option><option value="upstream">Upstream</option></select></label>
          <Link to="/requests" className="inline-flex items-center gap-1 text-sm underline underline-offset-4">Requests <ArrowUpRight className="size-4" /></Link>
        </div>
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        {([
          ["Request volume", "Requests per interval", "requests"],
          ["Decode speed", "Average output tokens/s", "decode_tps_avg"],
          ["Time to first token", "p95 latency to generated output", "ttft_p95_ms"],
        ] as const).map(([title, description, metric], index) => <Card key={metric} className={`gap-4 shadow-none ${index === 0 ? "lg:col-span-2" : ""}`}>
          <CardHeader><CardTitle>{title}</CardTitle><CardDescription>{description} · by {by}</CardDescription></CardHeader>
          <CardContent>{seriesQ.isPending ? <Skeleton className="h-60 w-full" /> : <Trend items={items} metric={metric} window={window} empty={failed ? "Telemetry unavailable. Retry the refresh above." : "No measurements in this time window yet."} />}</CardContent>
        </Card>)}
      </div>
    </section>
  </div>
}
