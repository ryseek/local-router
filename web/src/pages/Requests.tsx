import { useRef, useState, type ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"
import { api, type Modality, type Outcome, type RequestFilters, type RequestLog } from "@/lib/api"
import { ago, int, ms, tokPerSec } from "@/lib/format"
import { Button } from "@/components/ui/button"
import { OutcomeBadge } from "@/components/outcome-badge"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { Usage } from "@/components/usage"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

const ALL = "all"
const OUTCOMES: Outcome[] = ["ok", "cancelled", "upstream_error", "client_error", "router_error"]

interface FilterState {
  model: string
  upstream: string
  outcome: string
  stream: string
  modality: string
}

const defaultFilters: FilterState = { model: ALL, upstream: ALL, outcome: ALL, stream: ALL, modality: ALL }

function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: string
  options: { value: string; label: string }[]
  onChange: (value: string) => void
}) {
  return (
    <div className="flex items-center gap-1.5">
      <span className="text-xs text-muted-foreground">{label}</span>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger className="h-8 w-36" size="sm" aria-label={label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}

function Detail({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-border/60 py-1.5">
      <span className="shrink-0 text-muted-foreground">{label}</span>
      <span className="min-w-0 text-right font-medium break-all">{value}</span>
    </div>
  )
}

export default function Requests() {
  const [filters, setFilters] = useState<FilterState>(defaultFilters)
  const [selected, setSelected] = useState<RequestLog | null>(null)
  const [pageSize, setPageSize] = useState(50)
  const [view, setView] = useState<"log" | "usage">("usage")
  const [cursors, setCursors] = useState<(string | undefined)[]>([undefined])
  const [auto, setAuto] = useState(true)
  const topRef = useRef<HTMLDivElement>(null)
  const page = cursors.length

  const modelsQ = useQuery({ queryKey: ["models"], queryFn: () => api.listModels(), enabled: view === "log" })
  const upstreamsQ = useQuery({ queryKey: ["upstreams"], queryFn: () => api.listUpstreams(), enabled: view === "log" })

  const apiFilters: RequestFilters = {
    limit: pageSize,
    cursor: cursors[page - 1],
    model: filters.model === ALL ? undefined : filters.model,
    upstream_id: filters.upstream === ALL ? undefined : filters.upstream,
    outcome: filters.outcome === ALL ? undefined : (filters.outcome as Outcome),
    stream: filters.stream === ALL ? undefined : filters.stream === "true",
    modality: filters.modality === ALL ? undefined : (filters.modality as Modality),
  }

  const q = useQuery({
    queryKey: ["requests", apiFilters],
    queryFn: () => api.listRequests(apiFilters),
    // Keep visited pages stable while inspecting history, without shifting a
    // page in the background. Auto-refresh therefore only polls the newest
    // page; deeper pages stay frozen until revisited.
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    enabled: view === "log",
    refetchInterval: view === "log" && auto && page === 1 ? 5_000 : false,
  })

  const items = q.data?.items ?? []
  // Background auto-refreshes shouldn't flicker the controls; only treat a
  // fetch as blocking when the user navigated (page ≥ 2 or auto off).
  const busy = q.isFetching && !(auto && view === "log" && page === 1)
  const changePage = (next: (string | undefined)[]) => {
    setCursors(next)
    topRef.current?.scrollIntoView({ block: "start" })
  }
  const set = (key: keyof FilterState) => (value: string) => {
    setFilters((f) => ({ ...f, [key]: value }))
    setCursors([undefined])
  }

  const pagination = (location: string) => (
    <nav aria-label={`${location} request pagination`} className="flex flex-wrap items-center justify-between gap-3">
      <p role="status" className="text-sm text-muted-foreground tabular-nums">
        Page {page}{q.isPending ? " · Loading…" : items.length > 0 ? ` · Requests ${((page - 1) * pageSize + 1).toLocaleString()}–${((page - 1) * pageSize + items.length).toLocaleString()}` : ""}
      </p>
      <div className="flex items-center gap-2">
        <Button variant="outline" size="sm" disabled={page === 1 || busy} onClick={() => changePage([undefined])}>First</Button>
        <Button variant="outline" size="sm" disabled={page === 1 || busy} onClick={() => changePage(cursors.slice(0, -1))}>Previous</Button>
        <Button variant="outline" size="sm" disabled={!q.data?.next_cursor || busy || q.isError} onClick={() => { if (q.data?.next_cursor) changePage([...cursors, q.data.next_cursor]) }}>Next</Button>
      </div>
    </nav>
  )

  const modelOptions = [
    { value: ALL, label: "all" },
    ...[...new Set((modelsQ.data ?? []).map((m) => m.model_id))].sort().map((id) => ({
      value: id,
      label: id,
    })),
  ]
  const upstreamOptions = [
    { value: ALL, label: "all" },
    ...(upstreamsQ.data ?? []).map((u) => ({ value: u.id, label: u.name })),
  ]

  return (
    <div ref={topRef} className="flex scroll-mt-4 flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">{view === "log" ? "Requests" : "Usage"}</h1>
          <p className="text-sm text-muted-foreground">
            {view === "log" ? "Every proxied request, newest first." : "Tokens, requests, latency, and errors."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex rounded-lg bg-muted p-1" aria-label="Requests view">
            <Button size="sm" variant={view === "log" ? "secondary" : "ghost"} aria-pressed={view === "log"} className={view === "log" ? "bg-background shadow-none" : "text-muted-foreground"} onClick={() => setView("log")}>Log</Button>
            <Button size="sm" variant={view === "usage" ? "secondary" : "ghost"} aria-pressed={view === "usage"} className={view === "usage" ? "bg-background shadow-none" : "text-muted-foreground"} onClick={() => setView("usage")}>Usage</Button>
          </div>
        </div>
      </div>

      {view === "usage" && <Usage />}
      {view === "log" && (
        <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <FilterSelect label="model" value={filters.model} options={modelOptions} onChange={set("model")} />
        <FilterSelect
          label="upstream"
          value={filters.upstream}
          options={upstreamOptions}
          onChange={set("upstream")}
        />
        <FilterSelect
          label="outcome"
          value={filters.outcome}
          options={[{ value: ALL, label: "all" }, ...OUTCOMES.map((o) => ({ value: o, label: o }))]}
          onChange={set("outcome")}
        />
        <FilterSelect
          label="stream"
          value={filters.stream}
          options={[
            { value: ALL, label: "all" },
            { value: "true", label: "stream" },
            { value: "false", label: "non-stream" },
          ]}
          onChange={set("stream")}
        />
        <FilterSelect
          label="modality"
          value={filters.modality}
          options={[
            { value: ALL, label: "all" },
            { value: "text", label: "text" },
            { value: "image", label: "image" },
          ]}
          onChange={set("modality")}
        />
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          Rows per page
          <select
            className="h-9 rounded-md border border-input bg-background px-2 text-sm text-foreground focus-visible:outline-2 focus-visible:outline-ring"
            value={pageSize}
            onChange={(event) => { setPageSize(Number(event.target.value)); setCursors([undefined]) }}
          >
            {[25, 50, 100].map((size) => <option key={size} value={size}>{size}</option>)}
          </select>
        </label>
        <div
          className="flex items-center gap-2 text-xs text-muted-foreground"
          title="Refresh the newest page every 5 seconds. Paused while you browse older pages."
        >
          <label htmlFor="auto-refresh" className="cursor-pointer">Auto-refresh</label>
          <Switch id="auto-refresh" size="sm" checked={auto} onCheckedChange={setAuto} aria-label="Auto-refresh request log" />
        </div>
      </div>

      {q.isError && (
        <div className="flex flex-wrap items-center gap-3" role="alert">
          <p className="text-sm text-destructive">Failed to load requests: {q.error.message}</p>
          <Button variant="outline" size="sm" disabled={busy} onClick={() => void q.refetch()}>Retry</Button>
        </div>
      )}

      {pagination("Top")}

      <div className="min-w-0 rounded-xl border" aria-busy={busy}>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Time</TableHead>
              <TableHead>Model</TableHead>
              <TableHead>Upstream</TableHead>
              <TableHead>Endpoint</TableHead>
              <TableHead>Stream</TableHead>
              <TableHead>Outcome</TableHead>
              <TableHead className="text-right">In</TableHead>
              <TableHead className="text-right">Cache hit / miss tokens</TableHead>
              <TableHead className="text-right">Out</TableHead>
              <TableHead className="text-right">Reasoning</TableHead>
              <TableHead className="text-right">TTFT</TableHead>
              <TableHead className="text-right">Duration</TableHead>
              <TableHead className="text-right">Uncached prefill t/s</TableHead>
              <TableHead className="text-right">Decode t/s</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {q.isPending &&
              Array.from({ length: 8 }, (_, i) => (
                <TableRow key={i}>
                  <TableCell colSpan={14}>
                    <Skeleton className="h-6 w-full" />
                  </TableCell>
                </TableRow>
              ))}
            {!q.isPending && items.length === 0 && !q.isError && (
              <TableRow>
                <TableCell colSpan={14} className="py-10 text-center text-sm text-muted-foreground">
                  No requests match these filters.
                </TableCell>
              </TableRow>
            )}
            {items.map((row) => (
              <TableRow
                key={row.id}
                className="cursor-pointer"
                onClick={() => setSelected(row)}
              >
                <TableCell className="whitespace-nowrap text-muted-foreground">
                  {ago(row.created_at)}
                </TableCell>
                <TableCell className="max-w-40 truncate font-medium">{row.requested_model}</TableCell>
                <TableCell className="max-w-32 truncate">{row.upstream_name ?? "—"}</TableCell>
                <TableCell>{row.endpoint}</TableCell>
                <TableCell>{row.stream ? "stream" : "—"}</TableCell>
                <TableCell>
                  <OutcomeBadge outcome={row.outcome} />
                </TableCell>
                <TableCell className="text-right tabular-nums">{int(row.prompt_tokens)}</TableCell>
                <TableCell className="text-right tabular-nums">{row.cached_prompt_tokens == null ? <span className="text-muted-foreground">Unknown</span> : `${int(row.cached_prompt_tokens)} / ${int(row.uncached_prompt_tokens)}`}</TableCell>
                <TableCell className="text-right tabular-nums">{int(row.completion_tokens)}</TableCell>
                <TableCell className="text-right tabular-nums">{int(row.reasoning_tokens)}</TableCell>
                <TableCell className="text-right tabular-nums">{ms(row.ttft_ms)}</TableCell>
                <TableCell className="text-right tabular-nums">{ms(row.duration_ms)}</TableCell>
                <TableCell className="text-right tabular-nums">{tokPerSec(row.uncached_prefill_tps)}</TableCell>
                <TableCell className="text-right tabular-nums">{tokPerSec(row.decode_tps)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      {pagination("Bottom")}
        </>
      )}

      <Sheet open={selected !== null} onOpenChange={(open) => !open && setSelected(null)}>
        <SheetContent side="right" className="w-[440px] overflow-y-auto sm:max-w-[440px]">
          <SheetHeader>
            <SheetTitle>Request detail</SheetTitle>
            <SheetDescription>{selected?.id}</SheetDescription>
          </SheetHeader>
          {selected && (
            <div className="flex flex-col gap-1 px-4 pb-8 text-sm">
              <Detail label="Created" value={new Date(selected.created_at).toLocaleString()} />
              <Detail label="Endpoint" value={selected.endpoint} />
              <Detail label="Model" value={selected.requested_model} />
              <Detail label="Upstream" value={selected.upstream_name ?? "—"} />
              <Detail label="Outcome" value={<OutcomeBadge outcome={selected.outcome} />} />
              <Detail label="Status code" value={selected.status_code ?? "—"} />
              <Detail label="Stream" value={selected.stream ? "yes" : "no"} />
              <Detail label="Modality" value={selected.modality} />
              <Detail label="Reasoning effort" value={selected.reasoning_effort ?? "—"} />
              <Detail label="Token source" value={selected.token_source} />
              <Detail label="Prompt tokens" value={int(selected.prompt_tokens)} />
              <Detail label="Cache hit tokens" value={selected.cached_prompt_tokens == null ? "Not reported" : int(selected.cached_prompt_tokens)} />
              <Detail label="Cache miss tokens" value={selected.uncached_prompt_tokens == null ? "Unknown" : int(selected.uncached_prompt_tokens)} />
              <Detail label="Completion tokens" value={int(selected.completion_tokens)} />
              <Detail label="Reasoning tokens" value={int(selected.reasoning_tokens)} />
              <Detail label="TTFT" value={ms(selected.ttft_ms)} />
              <Detail label="Duration" value={ms(selected.duration_ms)} />
              <Detail label="Uncached prefill (estimate)" value={tokPerSec(selected.uncached_prefill_tps)} />
              <Detail label="Prompt throughput (includes cache)" value={tokPerSec(selected.prefill_tps)} />
              <Detail label="Decode speed" value={tokPerSec(selected.decode_tps)} />
              <Detail label="Client" value={selected.client ?? "—"} />
              {selected.error && (
                <div className="mt-3">
                  <p className="mb-1 text-muted-foreground">Error</p>
                  <pre className="max-h-64 overflow-auto rounded-md bg-destructive/10 p-3 text-xs whitespace-pre-wrap text-destructive">
                    {selected.error}
                  </pre>
                </div>
              )}
            </div>
          )}
        </SheetContent>
      </Sheet>
    </div>
  )
}
