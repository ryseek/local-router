import { useEffect, useRef, useState, type ReactNode } from "react"
import { useInfiniteQuery, useQuery } from "@tanstack/react-query"
import { api, type Modality, type Outcome, type RequestFilters, type RequestLog } from "@/lib/api"
import { ago, int, ms, tokPerSec } from "@/lib/format"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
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
        <SelectTrigger className="h-8 w-36" size="sm">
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

export function OutcomeBadge({ outcome }: { outcome: Outcome }) {
  const cls =
    outcome === "ok"
      ? "border-transparent bg-emerald-500/15 text-emerald-500"
      : outcome === "cancelled"
        ? "border-transparent bg-amber-500/15 text-amber-500"
        : "border-transparent bg-destructive/15 text-destructive"
  return (
    <Badge variant="outline" className={cls}>
      {outcome}
    </Badge>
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

  const modelsQ = useQuery({ queryKey: ["models"], queryFn: () => api.listModels() })
  const upstreamsQ = useQuery({ queryKey: ["upstreams"], queryFn: () => api.listUpstreams() })

  const apiFilters: RequestFilters = {
    limit: 50,
    model: filters.model === ALL ? undefined : filters.model,
    upstream_id: filters.upstream === ALL ? undefined : filters.upstream,
    outcome: filters.outcome === ALL ? undefined : (filters.outcome as Outcome),
    stream: filters.stream === ALL ? undefined : filters.stream === "true",
    modality: filters.modality === ALL ? undefined : (filters.modality as Modality),
  }

  const q = useInfiniteQuery({
    queryKey: ["requests", apiFilters],
    queryFn: ({ pageParam }) =>
      api.listRequests({ ...apiFilters, cursor: pageParam as string | undefined }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
  })

  const items = q.data?.pages.flatMap((p) => p.items) ?? []
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = q

  const sentinelRef = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    const el = sentinelRef.current
    if (!el || !hasNextPage) return
    const io = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) void fetchNextPage()
      },
      { rootMargin: "600px" },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [hasNextPage, fetchNextPage])

  const set = (key: keyof FilterState) => (value: string) =>
    setFilters((f) => ({ ...f, [key]: value }))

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
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Requests</h1>
        <p className="text-sm text-muted-foreground">Every proxied request, newest first.</p>
      </div>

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
      </div>

      {q.isError && (
        <p className="text-sm text-destructive">Failed to load requests: {q.error.message}</p>
      )}

      <div className="rounded-xl border">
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

      <div className="flex items-center gap-3 text-sm text-muted-foreground">
        {isFetchingNextPage && <span>Loading more…</span>}
        {hasNextPage && !isFetchingNextPage && (
          <Button variant="outline" size="sm" onClick={() => void fetchNextPage()}>
            Load more
          </Button>
        )}
        {hasNextPage && <div ref={sentinelRef} aria-hidden className="h-px w-full" />}
      </div>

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
              <Detail label="Effective prefill (includes cache)" value={tokPerSec(selected.prefill_tps)} />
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
