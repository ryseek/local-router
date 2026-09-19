import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Activity, Server, Sparkles, TriangleAlert } from "lucide-react"
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { api, type Outcome, type UsageDay, type UsageErrorRow, type UsageModelStat, type UsageUpstreamStat } from "@/lib/api"
import { ago, compact, int, ms, tokPerSec } from "@/lib/format"
import { Button } from "@/components/ui/button"
import { OutcomeBadge } from "@/components/outcome-badge"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"

const HEATMAP_DAYS = 364
const CELL = 11
const GAP = 3
const tooltipStyle = { background: "var(--popover)", border: "1px solid var(--border)", borderRadius: "var(--radius)", color: "var(--popover-foreground)", fontSize: 12 }

const utcKey = (d: Date) =>
  `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`

interface HeatCell {
  key: string
  date: Date | null
  tokens: number
  requests: number
  errors: number
  level: 0 | 1 | 2 | 3 | 4
}

/** Columns of seven (Sunday-first) cells covering the past HEATMAP_DAYS days, UTC-aligned. */
function buildHeatmap(days: UsageDay[]): { columns: HeatCell[][]; months: { col: number; label: string }[] } {
  const byDay = new Map(days.map((d) => [d.day, d]))
  const max = [...byDay.values()].map((d) => d.tokens).filter((t) => t > 0).sort((a, b) => a - b)
  const q = (p: number) => (max.length ? max[Math.min(max.length - 1, Math.floor(p * (max.length - 1)))] : 0)
  const [q1, q2, q3] = [q(0.2), q(0.4), q(0.6)]
  const levelOf = (t: number): HeatCell["level"] => (!t ? 0 : t <= q1 ? 1 : t <= q2 ? 2 : t <= q3 ? 3 : 4)

  const end = new Date()
  const start = new Date(Date.UTC(end.getUTCFullYear(), end.getUTCMonth(), end.getUTCDate() - (HEATMAP_DAYS - 1)))
  start.setUTCDate(start.getUTCDate() - start.getUTCDay())
  const columns: HeatCell[][] = []
  for (let col = start.getTime(); col <= end.getTime(); col += 7 * 86_400_000) {
    const column: HeatCell[] = []
    for (let row = 0; row < 7; row++) {
      const date = new Date(col + row * 86_400_000)
      const key = utcKey(date)
      const future = date > end
      const entry = byDay.get(key)
      column.push({
        key,
        date: future ? null : date,
        tokens: entry?.tokens ?? 0,
        requests: entry?.requests ?? 0,
        errors: entry?.errors ?? 0,
        level: future ? 0 : levelOf(entry?.tokens ?? 0),
      })
    }
    columns.push(column)
  }

  const months: { col: number; label: string }[] = []
  let lastMonth = -1
  let lastLabel = -10
  columns.forEach((column, index) => {
    // A week belongs to the month holding its Thursday — the ISO convention
    // keeps month labels one per calendar month without adjacent collisions.
    const thursday = column[3]?.date ?? column.find((c) => c.date !== null)?.date ?? null
    if (!thursday) return
    const month = thursday.getUTCMonth()
    if (month === lastMonth) return
    if (index - lastLabel < 4) return
    lastMonth = month
    lastLabel = index
    months.push({ col: index, label: thursday.toLocaleString("en-US", { month: "short", timeZone: "UTC" }) })
  })
  return { columns, months }
}

const cellColor = ["var(--muted)", "color-mix(in oklch, var(--chart-1) 25%, var(--muted))", "color-mix(in oklch, var(--chart-1) 45%, var(--muted))", "color-mix(in oklch, var(--chart-1) 70%, var(--muted))", "var(--chart-1)"] as const

function Heatmap({ days }: { days: UsageDay[] }) {
  const [hover, setHover] = useState<HeatCell | null>(null)
  const { columns, months } = useMemo(() => buildHeatmap(days), [days])
  const latest = [...days].reverse().find((d) => d.tokens > 0)
  const shown = hover ?? (latest ? { key: latest.day, date: new Date(`${latest.day}T00:00:00Z`), tokens: latest.tokens, requests: latest.requests, errors: latest.errors, level: 4 } as HeatCell : null)
  return (
    <section aria-labelledby="heatmap-heading" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 id="heatmap-heading" className="text-lg font-semibold tracking-tight">Past year</h2>
        <span className="text-sm text-muted-foreground">tokens per day</span>
      </div>
      <div className="min-w-0 overflow-x-auto pb-1">
        <div style={{ display: "grid", gridTemplateColumns: `repeat(${columns.length}, ${CELL}px)`, columnGap: `${GAP}px`, marginBottom: 6 }}>
          {columns.map((_, col) => {
            const month = months.find((m) => m.col === col)
            return (
              <span key={col} style={{ gridColumnStart: col + 1, fontSize: 10, lineHeight: "12px", color: "var(--muted-foreground)", whiteSpace: "nowrap" }}>
                {month?.label ?? ""}
              </span>
            )
          })}
        </div>
        <div
          className="w-fit"
          style={{ display: "grid", gridTemplateRows: `repeat(7, ${CELL}px)`, gridAutoFlow: "column", columnGap: `${GAP}px`, rowGap: `${GAP}px` }}
          role="img"
          aria-label={`Daily token usage for the past year across ${columns.length} weeks`}
        >
          {columns.flat().map((cell) =>
            cell.date === null ? (
              <i key={cell.key} style={{ width: CELL, height: CELL, visibility: "hidden" }} />
            ) : (
              <i
                key={cell.key}
                onMouseEnter={() => setHover(cell)}
                onMouseLeave={() => setHover(null)}
                title={`${cell.key} · ${compact(cell.tokens)} tokens · ${int(cell.requests)} requests`}
                aria-label={`${cell.key}: ${compact(cell.tokens)} tokens, ${int(cell.requests)} requests`}
                style={{ width: CELL, height: CELL, borderRadius: 2, background: cellColor[cell.level], cursor: cell.tokens ? "default" : undefined, outline: hover?.key === cell.key ? "1px solid var(--ring)" : undefined, outlineOffset: 1 }}
              />
            )
          )}
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p role="status" className="min-w-40 text-sm text-muted-foreground tabular-nums">
          {shown?.date
            ? `${shown.date.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" })} · ${compact(shown.tokens)} tokens · ${int(shown.requests)} requests`
            : "No traffic in the past year."}
        </p>
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          Less
          {cellColor.map((color, level) => (
            <i key={level} style={{ width: 10, height: 10, borderRadius: 2, background: color, display: "inline-block" }} />
          ))}
          More
        </div>
      </div>
    </section>
  )
}

function StatStrip({ children }: { children: React.ReactNode }) {
  return <dl className="grid grid-cols-2 overflow-hidden rounded-xl border bg-card sm:grid-cols-3 lg:grid-cols-6">{children}</dl>
}

function StripItem({ label, value, muted }: { label: string; value: React.ReactNode; muted?: boolean }) {
  return (
    <div className="min-w-0 border-t border-border/60 px-4 py-4 sm:border-t-0 sm:border-l sm:first:border-l-0 lg:py-5">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className={`mt-1.5 text-xl font-semibold tracking-tight tabular-nums lg:text-2xl ${muted ? "text-muted-foreground" : ""}`}>{value}</dd>
    </div>
  )
}

function SectionTitle({ title, caption, children }: { title: string; caption: string; children?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-3">
      <div>
        <h3 className="text-lg font-semibold tracking-tight">{title}</h3>
        <p className="mt-1 text-sm text-muted-foreground">{caption}</p>
      </div>
      {children}
    </div>
  )
}

function ModelAvatar({ name }: { name: string }) {
  const letter = (name.match(/[a-z0-9]/i)?.[0] ?? "?").toUpperCase()
  return (
    <span aria-hidden className="flex size-8 shrink-0 items-center justify-center rounded-full border border-border bg-muted text-xs font-semibold">
      {letter}
    </span>
  )
}

function TokenCell({ total, inTok, outTok, share }: { total: number; inTok: number; outTok: number; share: number }) {
  return (
    <div className="flex min-w-24 flex-col items-end gap-1">
      <span className="font-medium tabular-nums">{compact(total)}</span>
      <span className="h-1 w-full max-w-40 overflow-hidden rounded-full bg-muted" role="presentation">
        <span className="block h-full rounded-full" style={{ width: `${Math.round(share * 100)}%`, background: "var(--chart-1)" }} />
      </span>
      <span className="text-xs text-muted-foreground tabular-nums">↑{compact(inTok)} ↓{compact(outTok)}</span>
    </div>
  )
}

const tps = (value: number | null) => (value == null || !Number.isFinite(value) ? "—" : value >= 1_000 ? `${compact(value)} tok/s` : tokPerSec(value))

const pct = (part: number, whole: number) => (whole > 0 ? `${Math.round((part / whole) * 10_000) / 100}%` : "—")

function ModelsPanel({ models }: { models: UsageModelStat[] }) {
  const totals = useMemo(() => models.reduce(
    (acc, m) => ({ inTok: acc.inTok + m.prompt_tokens, outTok: acc.outTok + m.completion_tokens, cached: acc.cached + m.cached_prompt_tokens, hits: acc.hits + m.cache_hits, misses: acc.misses + m.cache_misses, weight: acc.weight + (m.decode_tps_weighted == null ? 0 : Math.max(m.completion_tokens, 0)), weighted: acc.weighted + (m.decode_tps_weighted ?? 0) * Math.max(m.completion_tokens, 0), maxTokens: Math.max(acc.maxTokens, m.prompt_tokens + m.completion_tokens) }),
    { inTok: 0, outTok: 0, cached: 0, hits: 0, misses: 0, weight: 0, weighted: 0, maxTokens: 0 }
  ), [models])
  const known = totals.hits + totals.misses
  const weightedDecode = totals.weight > 0 ? totals.weighted / totals.weight : null
  return (
    <div className="flex flex-col gap-6">
      <dl className="grid gap-x-6 gap-y-4 border-b border-border/60 pb-6 sm:grid-cols-3">
        <div>
          <dt className="text-sm text-muted-foreground">Token mix</dt>
          <dd className="mt-1 font-medium tabular-nums">{compact(totals.inTok)} in · {compact(totals.outTok)} out</dd>
          <dd className="mt-0.5 text-xs text-muted-foreground tabular-nums">{compact(totals.inTok + totals.outTok)} total</dd>
        </div>
        <div>
          <dt className="text-sm text-muted-foreground">Cache hit rate</dt>
          <dd className="mt-1 font-medium tabular-nums text-chart-2">{known ? pct(totals.hits, known) : "—"}</dd>
          <dd className="mt-0.5 text-xs text-muted-foreground tabular-nums">{compact(totals.cached)} reused</dd>
        </div>
        <div>
          <dt className="text-sm text-muted-foreground">Decode</dt>
          <dd className="mt-1 font-medium tabular-nums">{tps(weightedDecode)}</dd>
          <dd className="mt-0.5 text-xs text-muted-foreground">weighted by output</dd>
        </div>
      </dl>
      <div className="min-w-0 rounded-xl border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Model</TableHead>
              <TableHead className="text-right">Requests</TableHead>
              <TableHead className="text-right">Tokens</TableHead>
              <TableHead className="text-right">Avg/req</TableHead>
              <TableHead className="text-right">Prefill</TableHead>
              <TableHead className="text-right">Decode</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {models.map((m) => {
              const total = m.prompt_tokens + m.completion_tokens
              return (
                <TableRow key={m.model}>
                  <TableCell>
                    <div className="flex items-center gap-3">
                      <ModelAvatar name={m.model} />
                      <span className="max-w-48 truncate font-medium">{m.model}</span>
                    </div>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{int(m.requests)}</TableCell>
                  <TableCell className="text-right">
                    <TokenCell total={total} inTok={m.prompt_tokens} outTok={m.completion_tokens} share={totals.maxTokens ? total / totals.maxTokens : 0} />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{compact(m.requests ? total / m.requests : null)}</TableCell>
                  <TableCell className="text-right tabular-nums">{tps(m.prefill_tps_p50)}</TableCell>
                  <TableCell className="text-right tabular-nums">{tps(m.decode_tps_weighted)}</TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </div>
    </div>
  )
}

function ActivityPanel({ days }: { days: UsageDay[] }) {
  const recent = useMemo(() => {
    const rows = days.slice(-90)
    const values = rows.map((d) => d.requests)
    const peak = rows.reduce<{ day: string; requests: number } | null>((best, d) => (!best || d.requests > best.requests ? { day: d.day, requests: d.requests } : best), null)
    const busiestTokens = rows.reduce<{ day: string; tokens: number } | null>((best, d) => (!best || d.tokens > best.tokens ? { day: d.day, tokens: d.tokens } : best), null)
    const sorted = [...values].sort((a, b) => a - b)
    const median = sorted.length ? (sorted[Math.floor((sorted.length - 1) / 2)] + sorted[Math.ceil((sorted.length - 1) / 2)]) / 2 : null
    const avg = values.length ? values.reduce((a, b) => a + b, 0) / values.length : null
    return { rows: rows.map((d) => ({ day: d.day, requests: d.requests, tokens: d.tokens })), peak, busiestTokens, median, avg }
  }, [days])
  if (!days.length) return <p className="py-8 text-center text-sm text-muted-foreground">No activity recorded in the past year.</p>
  return (
    <div className="flex flex-col gap-6">
      <dl className="grid gap-x-6 gap-y-4 border-b border-border/60 pb-6 sm:grid-cols-3">
        <div>
          <dt className="text-sm text-muted-foreground">Busiest day</dt>
          <dd className="mt-1 font-medium tabular-nums">{int(recent.peak?.requests)} requests</dd>
          <dd className="mt-0.5 text-xs text-muted-foreground">{recent.peak?.day ?? "—"}</dd>
        </div>
        <div>
          <dt className="text-sm text-muted-foreground">Heaviest token day</dt>
          <dd className="mt-1 font-medium tabular-nums">{compact(recent.busiestTokens?.tokens)} tokens</dd>
          <dd className="mt-0.5 text-xs text-muted-foreground">{recent.busiestTokens?.day ?? "—"}</dd>
        </div>
        <div>
          <dt className="text-sm text-muted-foreground">Daily average / median</dt>
          <dd className="mt-1 font-medium tabular-nums">{recent.avg == null ? "—" : `${int(recent.avg)} / ${int(recent.median)}`}</dd>
          <dd className="mt-0.5 text-xs text-muted-foreground">requests across active days</dd>
        </div>
      </dl>
      <div className="h-60 min-w-0" role="img" aria-label="Requests per day over the last 90 days">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={recent.rows} margin={{ top: 8, right: 8, left: 0, bottom: 4 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="day" minTickGap={32} tickMargin={10} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} axisLine={false} tickLine={false} tickFormatter={(value: string) => new Date(`${value}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" })} />
            <YAxis width={44} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} axisLine={false} tickLine={false} allowDecimals={false} tickFormatter={(value: number) => int(value)} />
            <Tooltip contentStyle={tooltipStyle} formatter={(value, name) => [int(Number(value)), String(name)]} />
            <Bar name="requests" dataKey="requests" fill="var(--chart-1)" maxBarSize={14} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}

function ControllerPanel({ upstreams }: { upstreams: UsageUpstreamStat[] }) {
  const maxTokens = Math.max(1, ...upstreams.map((u) => u.prompt_tokens + u.completion_tokens))
  return (
    <div className="min-w-0 rounded-xl border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Controller</TableHead>
            <TableHead className="text-right">Requests</TableHead>
            <TableHead className="text-right">Tokens</TableHead>
            <TableHead className="text-right">Decode</TableHead>
            <TableHead className="text-right">P95 duration</TableHead>
            <TableHead className="text-right">Errors</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {upstreams.map((u) => {
            const total = u.prompt_tokens + u.completion_tokens
            return (
              <TableRow key={u.upstream}>
                <TableCell className="max-w-56 truncate font-medium">{u.upstream}</TableCell>
                <TableCell className="text-right tabular-nums">{int(u.requests)}</TableCell>
                <TableCell className="text-right">
                  <TokenCell total={total} inTok={u.prompt_tokens} outTok={u.completion_tokens} share={total / maxTokens} />
                </TableCell>
                <TableCell className="text-right tabular-nums">{tps(u.decode_tps_weighted)}</TableCell>
                <TableCell className="text-right tabular-nums">{ms(u.duration_p95_ms)}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {u.errors ? <span className="text-destructive tabular-nums">{int(u.errors)}</span> : <span className="text-muted-foreground">0</span>}
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </div>
  )
}

function ErrorsPanel({ errors }: { errors: UsageErrorRow[] }) {
  const totals = useMemo(() => {
    const acc = new Map<string, number>()
    for (const row of errors) acc.set(row.outcome, (acc.get(row.outcome) ?? 0) + row.requests)
    return [...acc.entries()].sort((a, b) => b[1] - a[1])
  }, [errors])
  if (!errors.length)
    return <p className="py-8 text-center text-sm text-muted-foreground">No failures recorded — every proxied request succeeded.</p>
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap gap-3">
        {totals.map(([outcome, count]) => (
          <div key={outcome} className="flex items-center gap-2 rounded-lg border bg-card px-3 py-2 text-sm">
            <OutcomeBadge outcome={outcome as Outcome} />
            <span className="font-medium tabular-nums">{int(count)}</span>
          </div>
        ))}
      </div>
      <div className="min-w-0 rounded-xl border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Outcome</TableHead>
              <TableHead>Model</TableHead>
              <TableHead className="text-right">Requests</TableHead>
              <TableHead className="text-right">Last seen</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {errors.map((row) => (
              <TableRow key={`${row.outcome}:${row.model}`}>
                <TableCell><OutcomeBadge outcome={row.outcome as Outcome} /></TableCell>
                <TableCell className="max-w-56 truncate font-medium">{row.model}</TableCell>
                <TableCell className="text-right tabular-nums">{int(row.requests)}</TableCell>
                <TableCell className="text-right text-muted-foreground">{ago(row.last_at)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  )
}

const TABS = [
  { value: "models", label: "Models", icon: Sparkles },
  { value: "activity", label: "Activity", icon: Activity },
  { value: "controller", label: "Controller", icon: Server },
  { value: "errors", label: "Errors", icon: TriangleAlert },
] as const

export function Usage() {
  const [tab, setTab] = useState<(typeof TABS)[number]["value"]>("models")
  const overviewQ = useQuery({ queryKey: ["usage", "overview"], queryFn: () => api.usageOverview(), refetchInterval: 30_000 })
  const dailyQ = useQuery({ queryKey: ["usage", "daily"], queryFn: () => api.usageDaily(), refetchInterval: 300_000 })
  const modelsQ = useQuery({ queryKey: ["usage", "models"], queryFn: () => api.usageModels(), refetchInterval: 30_000 })
  const upstreamsQ = useQuery({ queryKey: ["usage", "upstreams"], queryFn: () => api.usageUpstreams(), refetchInterval: 30_000 })
  const errorsQ = useQuery({ queryKey: ["usage", "errors"], queryFn: () => api.usageErrors(), refetchInterval: 30_000 })

  const o = overviewQ.data
  const days = useMemo(() => dailyQ.data ?? [], [dailyQ.data])
  const failed = [overviewQ, dailyQ, modelsQ, upstreamsQ, errorsQ].some((q) => q.isError)
  const loading = [overviewQ, dailyQ, modelsQ, upstreamsQ, errorsQ].some((q) => q.isPending)
  const status = failed ? "unreachable" : loading ? "connecting…" : "ready"

  const streak = useMemo(() => {
    const seen = new Set(days.map((d) => d.day))
    if (!seen.size) return 0
    const cursor = new Date(`${[...seen].sort().at(-1)!}T00:00:00Z`)
    let count = 0
    while (seen.has(utcKey(cursor))) {
      count += 1
      cursor.setUTCDate(cursor.getUTCDate() - 1)
    }
    return count
  }, [days])

  const loadingCell = <Skeleton className="ms-auto h-6 w-16" />

  return (
    <div className="flex flex-col gap-8">
      <header className="flex items-center justify-end gap-3">
        <span className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
          <i aria-hidden className={`size-1.5 rounded-full ${failed ? "bg-destructive" : loading ? "bg-chart-3" : "bg-chart-2"}`} />
          {status}
        </span>
      </header>

      {failed && (
        <div role="alert" className="flex flex-wrap items-center gap-3">
          <p className="text-sm text-destructive">Failed to load usage telemetry. {overviewQ.error?.message ?? dailyQ.error?.message ?? modelsQ.error?.message ?? upstreamsQ.error?.message ?? errorsQ.error?.message}</p>
          <Button variant="outline" size="sm" onClick={() => { for (const q of [overviewQ, dailyQ, modelsQ, upstreamsQ, errorsQ]) void q.refetch() }}>Retry</Button>
        </div>
      )}

      <section aria-label="Lifetime usage totals" className="flex flex-col gap-5">
        <div>
          <p className="text-sm text-muted-foreground">Proxied tokens</p>
          <div className="mt-1 text-5xl font-semibold tracking-tight tabular-nums">{o ? compact(o.prompt_tokens + o.completion_tokens) : loading ? <Skeleton className="h-12 w-44" /> : "—"}</div>
          <p className="mt-2 text-sm text-muted-foreground">Requests proxied through this controller</p>
        </div>
        <StatStrip>
          <StripItem label="Requests" value={o ? int(o.requests) : loadingCell} />
          <StripItem label="Sessions" value={o ? int(o.sessions) : loadingCell} />
          <StripItem label="Active days" value={days.length ? int(days.length) : loading ? loadingCell : <span className="text-muted-foreground">—</span>} />
          <StripItem label="Active streak" value={days.length ? (streak ? `${streak} ${streak === 1 ? "day" : "days"}` : <span className="text-muted-foreground">—</span>) : loading ? loadingCell : <span className="text-muted-foreground">—</span>} />
          <StripItem label="Success rate" value={o ? (o.requests ? `${Math.round((o.ok / o.requests) * 10_000) / 100}%` : <span className="text-muted-foreground">—</span>) : loadingCell} />
          <StripItem label="P95 latency" value={o ? ms(o.duration_p95_ms) : loadingCell} muted />
        </StatStrip>
      </section>

      {dailyQ.isPending && <Skeleton className="h-52 w-full" />}
      {!dailyQ.isPending && days.length > 0 && <Heatmap days={days} />}

      <Tabs value={tab} onValueChange={(value) => setTab(value as typeof tab)}>
        <TabsList variant="line" aria-label="Usage breakdown" className="w-full justify-start">
          {TABS.map(({ value, label, icon: Icon }) => (
            <TabsTrigger key={value} value={value} className="px-3">
              <Icon /> {label}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="models" className="flex flex-col gap-6 pt-4">
          <SectionTitle title="By model" caption="What each model was asked to do and how fast it did it — prefill, decode, time to first token, and the tail of the latency distribution." />
          {modelsQ.isPending ? <Skeleton className="h-52 w-full" /> : modelsQ.data?.length ? <ModelsPanel models={modelsQ.data} /> : <p className="py-8 text-center text-sm text-muted-foreground">No models have served a request yet.</p>}
        </TabsContent>
        <TabsContent value="activity" className="flex flex-col gap-6 pt-4">
          <SectionTitle title="Activity" caption="Where the traffic landed — peaks, streaks, and the daily rhythm of the past year." />
          {dailyQ.isPending ? <Skeleton className="h-52 w-full" /> : <ActivityPanel days={days} />}
        </TabsContent>
        <TabsContent value="controller" className="flex flex-col gap-6 pt-4">
          <SectionTitle title="By controller" caption="How each upstream carried its share of the traffic." />
          {upstreamsQ.isPending ? <Skeleton className="h-52 w-full" /> : upstreamsQ.data?.length ? <ControllerPanel upstreams={upstreamsQ.data} /> : <p className="py-8 text-center text-sm text-muted-foreground">No upstream has served a request yet.</p>}
        </TabsContent>
        <TabsContent value="errors" className="flex flex-col gap-6 pt-4">
          <SectionTitle title="Errors" caption="Failed outcomes grouped by model, most frequent first." />
          {errorsQ.isPending ? <Skeleton className="h-40 w-full" /> : <ErrorsPanel errors={errorsQ.data ?? []} />}
        </TabsContent>
      </Tabs>
    </div>
  )
}
