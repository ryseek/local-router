import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"
import { api, type SeriesItem, type StatsWindow } from "@/lib/api"
import { int, ms, tokPerSec } from "@/lib/format"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"

const WINDOWS: StatsWindow[] = ["1h", "24h", "7d"]
const PALETTE = [
  "var(--chart-1)",
  "var(--chart-2)",
  "var(--chart-3)",
  "var(--chart-4)",
  "var(--chart-5)",
]

type ChartRow = Record<string, string | number | null>

/** Pivot series items into one row per bucket, keyed by `<metric>:<series_name>`. */
function pivotSeries(items: SeriesItem[]): { rows: ChartRow[]; names: string[] } {
  const buckets = new Map<string, ChartRow>()
  const names = new Set<string>()
  for (const it of items) {
    names.add(it.series_name)
    let row = buckets.get(it.bucket)
    if (!row) {
      row = { bucket: it.bucket }
      buckets.set(it.bucket, row)
    }
    row[`req:${it.series_name}`] = it.requests
    row[`decode:${it.series_name}`] = it.decode_tps_avg
    row[`ttft:${it.series_name}`] = it.ttft_p95_ms
  }
  const rows = [...buckets.values()].sort((a, b) =>
    String(a.bucket).localeCompare(String(b.bucket)),
  )
  return { rows, names: [...names].sort() }
}

function bucketTick(bucket: string, window: StatsWindow): string {
  const d = new Date(bucket)
  if (window === "7d" || window === "30d")
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric" })
  return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
}

const tooltipStyle = {
  background: "var(--popover)",
  border: "1px solid var(--border)",
  borderRadius: "var(--radius)",
  color: "var(--popover-foreground)",
  fontSize: 12,
} as const

export default function Dashboard() {
  const [window, setWindow] = useState<StatsWindow>("24h")

  const summaryQ = useQuery({
    queryKey: ["stats", "summary", window],
    queryFn: () => api.summary(window),
    refetchInterval: 10_000,
  })
  const seriesQ = useQuery({
    queryKey: ["stats", "series", window, "model"],
    queryFn: () => api.series(window, "model"),
    refetchInterval: 10_000,
  })

  const s = summaryQ.data
  const { rows, names } = pivotSeries(seriesQ.data ?? [])
  const loading = summaryQ.isPending || seriesQ.isPending
  const failed = summaryQ.isError || seriesQ.isError
  const empty = !loading && !failed && rows.length === 0

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Dashboard</h1>
          <p className="text-sm text-muted-foreground">Live request telemetry across all upstreams.</p>
        </div>
        <Tabs value={window} onValueChange={(v) => setWindow(v as StatsWindow)}>
          <TabsList>
            {WINDOWS.map((w) => (
              <TabsTrigger key={w} value={w}>
                {w}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      </div>

      {failed && (
        <Card>
          <CardContent className="pt-6 text-sm text-destructive">
            Failed to load stats: {(summaryQ.error ?? seriesQ.error)?.message}
          </CardContent>
        </Card>
      )}

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Requests</CardDescription>
            <CardTitle className="text-2xl">{s ? int(s.requests) : <Skeleton className="h-8 w-16" />}</CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Error rate</CardDescription>
            <CardTitle className="text-2xl">
              {s ? (
                s.requests > 0 ? (
                  <>
                    {((s.errors / s.requests) * 100).toFixed(1)}%{" "}
                    <span className="text-sm font-normal text-muted-foreground">({int(s.errors)})</span>
                  </>
                ) : (
                  "—"
                )
              ) : (
                <Skeleton className="h-8 w-16" />
              )}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Tokens in / out</CardDescription>
            <CardTitle className="text-2xl">
              {s ? (
                <>
                  {int(s.prompt_tokens)} / {int(s.completion_tokens)}
                </>
              ) : (
                <Skeleton className="h-8 w-28" />
              )}
            </CardTitle>
            <p className="text-xs text-muted-foreground">{s ? `reasoning ${int(s.reasoning_tokens)}` : ""}</p>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Avg decode</CardDescription>
            <CardTitle className="text-2xl">
              {s ? tokPerSec(s.decode_tps_avg) : <Skeleton className="h-8 w-20" />}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>TTFT p95</CardDescription>
            <CardTitle className="text-2xl">
              {s ? ms(s.ttft_p95_ms) : <Skeleton className="h-8 w-20" />}
            </CardTitle>
          </CardHeader>
        </Card>
      </div>

      {loading && !failed && (
        <div className="grid gap-4 xl:grid-cols-2">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-80 rounded-xl" />
          ))}
        </div>
      )}
      {empty && (
        <Card>
          <CardContent className="py-12 text-center text-sm text-muted-foreground">
            No requests recorded in the last {window}. Point a client at <code>/v1</code> to see traffic here.
          </CardContent>
        </Card>
      )}
      {!loading && !failed && rows.length > 0 && (
        <div className="grid gap-4 xl:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Requests per bucket</CardTitle>
              <CardDescription>Stacked by model</CardDescription>
            </CardHeader>
            <CardContent className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={rows}>
                  <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="bucket"
                    tickFormatter={(v: string) => bucketTick(v, window)}
                    tick={{ fontSize: 11, fill: "var(--muted-foreground)" }}
                    stroke="var(--border)"
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: "var(--muted-foreground)" }}
                    stroke="var(--border)"
                    allowDecimals={false}
                    width={36}
                  />
                  <Tooltip
                    contentStyle={tooltipStyle}
                    labelFormatter={(v) => new Date(String(v)).toLocaleString()}
                  />
                  <Legend />
                  {names.map((name, i) => (
                    <Bar
                      key={name}
                      name={name}
                      dataKey={`req:${name}`}
                      stackId="requests"
                      fill={PALETTE[i % PALETTE.length]}
                      maxBarSize={24}
                    />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Decode speed</CardTitle>
              <CardDescription>Average decode t/s per bucket, by model</CardDescription>
            </CardHeader>
            <CardContent className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={rows}>
                  <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="bucket"
                    tickFormatter={(v: string) => bucketTick(v, window)}
                    tick={{ fontSize: 11, fill: "var(--muted-foreground)" }}
                    stroke="var(--border)"
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: "var(--muted-foreground)" }}
                    stroke="var(--border)"
                    width={44}
                    tickFormatter={(v: number) => int(v)}
                  />
                  <Tooltip
                    contentStyle={tooltipStyle}
                    labelFormatter={(v) => new Date(String(v)).toLocaleString()}
                    formatter={(value, name) => [tokPerSec(Number(value)), String(name).replace("decode:", "")]}
                  />
                  <Legend />
                  {names.map((name, i) => (
                    <Line
                      key={name}
                      name={name}
                      dataKey={`decode:${name}`}
                      stroke={PALETTE[i % PALETTE.length]}
                      strokeWidth={2}
                      dot={false}
                      connectNulls
                    />
                  ))}
                </LineChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
          <Card className="xl:col-span-2">
            <CardHeader>
              <CardTitle>Time to first token</CardTitle>
              <CardDescription>p95 TTFT (ms) per bucket, by model</CardDescription>
            </CardHeader>
            <CardContent className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={rows}>
                  <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="bucket"
                    tickFormatter={(v: string) => bucketTick(v, window)}
                    tick={{ fontSize: 11, fill: "var(--muted-foreground)" }}
                    stroke="var(--border)"
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: "var(--muted-foreground)" }}
                    stroke="var(--border)"
                    width={44}
                    tickFormatter={(v: number) => ms(v)}
                  />
                  <Tooltip
                    contentStyle={tooltipStyle}
                    labelFormatter={(v) => new Date(String(v)).toLocaleString()}
                    formatter={(value, name) => [ms(Number(value)), String(name).replace("ttft:", "")]}
                  />
                  <Legend />
                  {names.map((name, i) => (
                    <Line
                      key={name}
                      name={name}
                      dataKey={`ttft:${name}`}
                      stroke={PALETTE[i % PALETTE.length]}
                      strokeWidth={2}
                      dot={false}
                      connectNulls
                    />
                  ))}
                </LineChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  )
}
