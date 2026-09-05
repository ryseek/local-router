import { useQuery } from "@tanstack/react-query"
import { Link } from "react-router"
import { api, type StatsWindow } from "@/lib/api"
import { int } from "@/lib/format"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"

const dollars = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" })
function money(value: number) {
  return value > 0 && value < 0.01 ? `< ${dollars.format(0.01)}` : dollars.format(value)
}

export function Savings({ window }: { window: StatsWindow }) {
  const query = useQuery({
    queryKey: ["stats", "savings", window],
    queryFn: () => api.savings(window),
    refetchInterval: 30_000,
  })
  const stats = query.data
  const configured = stats != null && stats.configured_models > 0

  return (
    <Card className="gap-4 shadow-none">
      <CardHeader className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle>Estimated local AI savings</CardTitle>
          <CardDescription className="mt-1">Cloud token cost avoided in the last {window} · USD</CardDescription>
        </div>
        <Link to="/upstreams" className="text-sm underline underline-offset-4">Configure model prices</Link>
      </CardHeader>
      <CardContent>
        {query.isPending && <Skeleton className="h-28 w-full" />}
        {query.isError && (
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3 text-sm" role="alert">
            <span>Couldn’t refresh savings.{stats ? " Showing the last estimate." : ""}</span>
            <Button size="sm" variant="outline" onClick={() => void query.refetch()}>Retry savings</Button>
          </div>
        )}
        {stats && !configured && (
          <p className="text-sm text-muted-foreground">
            Set read, cached-read, and output prices under Upstreams → expand a model’s upstream to estimate your savings.
          </p>
        )}
        {stats && configured && (
          <>
            <dl className="grid grid-cols-2 gap-5 sm:grid-cols-4">
              <div>
                <dt className="text-xs text-muted-foreground">Estimated savings</dt>
                <dd className="mt-1 text-2xl font-semibold tabular-nums">{stats.priced_requests > 0 || stats.requests === 0 ? money(stats.total_cost) : "—"}</dd>
                <dd className="mt-1 text-xs text-muted-foreground">{int(stats.priced_requests)} of {int(stats.requests)} requests priced</dd>
              </div>
              {([
                ["Read", stats.input_cost, stats.input_tokens],
                ["Cached read", stats.cached_input_cost, stats.cached_input_tokens],
                ["Output", stats.output_cost, stats.output_tokens],
              ] as const).map(([label, cost, tokens]) => (
                <div key={label}>
                  <dt className="text-xs text-muted-foreground">{label}</dt>
                  <dd className="mt-1 text-xl font-semibold tabular-nums">{money(cost)}</dd>
                  <dd className="mt-1 text-xs text-muted-foreground">{int(tokens)} tokens</dd>
                </div>
              ))}
            </dl>
            {(stats.unpriced_requests > 0 || stats.unknown_cache_requests > 0 || stats.missing_token_requests > 0 || stats.estimated_token_requests > 0) && (
              <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
                {stats.unpriced_requests > 0 && `${int(stats.unpriced_requests)} requests excluded because model prices are missing. `}
                {stats.unknown_cache_requests > 0 && `${int(stats.unknown_cache_requests)} requests have unknown cache usage; their input is priced at the read rate. `}
                {stats.missing_token_requests > 0 && `${int(stats.missing_token_requests)} requests have incomplete token counts; only available counts are included. `}
                {stats.estimated_token_requests > 0 && `${int(stats.estimated_token_requests)} requests use estimated token counts.`}
              </p>
            )}
          </>
        )}
        <p className="mt-4 border-t pt-3 text-xs leading-relaxed text-muted-foreground">
          Read × read price + cached read × cached-read price + output × output price, per million tokens.
          Uses logged usage and each model’s current comparison prices. Electricity and hardware costs are excluded.
        </p>
      </CardContent>
    </Card>
  )
}
