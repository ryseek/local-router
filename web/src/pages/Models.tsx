import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "react-router"
import { api, REASONING_LEVELS, type AdminModelOut } from "@/lib/api"
import { int } from "@/lib/format"
import { Badge } from "@/components/ui/badge"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

interface ModelGroup {
  model_id: string
  upstreams: string[]
  vision: boolean
  levels: string[]
  context: number | null
  output: number | null
}

/** Dedupe the flat catalog: one row per model_id, aggregating per-upstream metadata. */
function groupByModel(rows: AdminModelOut[]): ModelGroup[] {
  const groups = new Map<string, ModelGroup>()
  for (const row of rows) {
    let g = groups.get(row.model_id)
    if (!g) {
      g = { model_id: row.model_id, upstreams: [], vision: false, levels: [], context: null, output: null }
      groups.set(row.model_id, g)
    }
    if (!g.upstreams.includes(row.upstream_name)) g.upstreams.push(row.upstream_name)
    if (row.supports_vision) g.vision = true
    for (const level of row.reasoning_levels)
      if (!g.levels.includes(level)) g.levels.push(level)
    if (row.context_length != null && (g.context == null || row.context_length > g.context))
      g.context = row.context_length
    if (row.max_output_tokens != null && (g.output == null || row.max_output_tokens > g.output))
      g.output = row.max_output_tokens
  }
  return [...groups.values()]
    .map((g) => ({ ...g, levels: REASONING_LEVELS.filter((l) => g.levels.includes(l)) }))
    .sort((a, b) => a.model_id.localeCompare(b.model_id))
}

export default function Models() {
  const q = useQuery({ queryKey: ["models"], queryFn: () => api.listModels() })
  const groups = useMemo(() => groupByModel(q.data ?? []), [q.data])

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Models</h1>
        <p className="text-sm text-muted-foreground">
          Aggregated catalog across all upstreams. Manage capabilities and savings comparison prices on the{" "}
          <Link to="/upstreams" className="underline underline-offset-4">Upstreams page</Link>.
        </p>
      </div>

      {q.isError && <p className="text-sm text-destructive">Failed to load models: {q.error.message}</p>}

      <div className="rounded-xl border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Model</TableHead>
              <TableHead>Upstreams</TableHead>
              <TableHead>Vision</TableHead>
              <TableHead>Reasoning levels</TableHead>
              <TableHead className="text-right">Context length</TableHead>
              <TableHead className="text-right">Max output tokens</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {q.isPending && (
              <TableRow>
                <TableCell colSpan={6}>
                  <Skeleton className="h-8 w-full" />
                </TableCell>
              </TableRow>
            )}
            {!q.isPending && groups.length === 0 && !q.isError && (
              <TableRow>
                <TableCell colSpan={6} className="py-10 text-center text-sm text-muted-foreground">
                  No models in the catalog yet — add an upstream and run Discover.
                </TableCell>
              </TableRow>
            )}
            {groups.map((g) => (
              <TableRow key={g.model_id}>
                <TableCell className="font-medium">{g.model_id}</TableCell>
                <TableCell className="text-muted-foreground">{g.upstreams.join(", ") || "—"}</TableCell>
                <TableCell>
                  {g.vision ? (
                    <Badge variant="outline" className="border-transparent bg-sky-500/15 text-sky-500">
                      vision
                    </Badge>
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </TableCell>
                <TableCell>
                  {g.levels.length > 0 ? (
                    <div className="flex flex-wrap gap-1">
                      {g.levels.map((l) => (
                        <Badge key={l} variant="secondary">
                          {l}
                        </Badge>
                      ))}
                    </div>
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </TableCell>
                <TableCell className="text-right tabular-nums">{int(g.context)}</TableCell>
                <TableCell className="text-right tabular-nums">{int(g.output)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  )
}
