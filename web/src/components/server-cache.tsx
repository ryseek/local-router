import { useQuery } from "@tanstack/react-query"
import { api, type StatsWindow } from "@/lib/api"
import { int } from "@/lib/format"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"

const STATUS: Record<string, string> = {
  ok: "Receiving counters",
  collecting: "Collecting a baseline",
  reset: "Counters reset · rebuilding baseline",
  unsupported: "Cache counters unavailable",
  unavailable: "Metrics endpoint unreachable",
  invalid: "Metrics response could not be used",
  stale: "Sampling paused or delayed",
}

function duration(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)}s`
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`
  if (seconds < 86400) return `${(seconds / 3600).toFixed(1)}h`
  return `${(seconds / 86400).toFixed(1)}d`
}

export function ServerCache({ window }: { window: StatsWindow }) {
  const query = useQuery({
    queryKey: ["stats", "server-cache", window],
    queryFn: () => api.serverCache(window),
    refetchInterval: 30_000,
  })

  return (
    <Card className="gap-4 shadow-none">
      <CardHeader>
        <CardTitle>Server prefix cache</CardTitle>
        <CardDescription>
          Counter changes in the last {window} · all traffic reaching each upstream, including other clients.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {query.isPending && <Skeleton className="h-28 w-full" />}
        {query.isError && (
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3 text-sm" role="alert">
            <span>Couldn’t refresh server cache statistics.{query.data ? " Showing the last snapshot." : ""}</span>
            <Button size="sm" variant="outline" onClick={() => void query.refetch()}>Retry server cache</Button>
          </div>
        )}
        {query.data?.length === 0 && <p className="py-4 text-sm text-muted-foreground">Add or enable an upstream to start collecting server cache statistics.</p>}
        <div className="divide-y">
          {query.data?.map((server) => (
            <section key={server.upstream_id} className="py-4 first:pt-0" aria-label={`Server cache for ${server.upstream_name}`}>
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                <h3 className="min-w-0 break-all text-sm font-medium">{server.upstream_name}</h3>
                <span className="text-xs text-muted-foreground">{STATUS[server.status] ?? server.status}</span>
              </div>
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <div><dt className="text-xs text-muted-foreground">Token hit rate</dt><dd className="mt-1 text-xl font-semibold tabular-nums">{server.hit_rate == null ? "—" : `${(server.hit_rate * 100).toFixed(1)}%`}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Hit tokens</dt><dd className="mt-1 text-xl font-semibold tabular-nums">{int(server.hit_tokens)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Miss tokens</dt><dd className="mt-1 text-xl font-semibold tabular-nums">{int(server.miss_tokens)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Observed / selected window</dt><dd className="mt-1 text-xl font-semibold tabular-nums">{duration(server.observed_seconds)} <span className="text-sm font-normal text-muted-foreground">/ {window}</span></dd></div>
              </dl>
              <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
                {server.queried_tokens == null
                  ? server.status === "collecting"
                    ? "Waiting for two successful samples, about 30 seconds apart. History builds from collection onward."
                    : "This upstream must expose vLLM prefix cache counters at /metrics. Collection retries automatically every 30 seconds."
                  : server.queried_tokens === 0
                    ? "No cache lookups in the observed intervals. A hit rate is available once traffic arrives."
                    : `${int(server.queried_tokens)} tokens queried across measured intervals.`}
                {server.observed_to && ` Measured through ${new Date(server.observed_to).toLocaleTimeString()}.`}
                {server.unmeasured_samples > 0 && ` ${int(server.unmeasured_samples)} baseline or interrupted samples excluded.`}
              </p>
            </section>
          ))}
        </div>
        <p className="mt-3 border-t pt-3 text-xs leading-relaxed text-muted-foreground">
          Calculated from changes in /metrics counters, sampled every 30 seconds. Resets and sampling gaps are excluded.
          These server totals cannot identify cache usage for an individual request or supply uncached prefill measurements.
        </p>
      </CardContent>
    </Card>
  )
}
