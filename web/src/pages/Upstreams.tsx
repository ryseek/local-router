import { Fragment, useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronRight, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react"
import { toast } from "sonner"
import {
  api,
  REASONING_LEVELS,
  type ModelOut,
  type ModelPatch,
  type UpstreamCreate,
  type UpstreamOut,
  type UpstreamPatch,
} from "@/lib/api"
import { ago, ms } from "@/lib/format"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { ModelPrices } from "@/components/model-prices"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

function HealthChip({ upstreamId }: { upstreamId: string }) {
  const q = useQuery({
    queryKey: ["health", upstreamId],
    queryFn: () => api.checkHealth(upstreamId),
    refetchInterval: 30_000,
    retry: false,
  })
  if (q.isPending) return <Skeleton className="h-5 w-16 rounded-full" />
  if (q.isError)
    return (
      <Badge variant="outline" className="border-transparent bg-destructive/15 text-destructive">
        unreachable
      </Badge>
    )
  return q.data.ok ? (
    <Badge variant="outline" className="border-transparent bg-emerald-500/15 text-emerald-500">
      ok · {ms(q.data.latency_ms)}
    </Badge>
  ) : (
    <Badge
      variant="outline"
      className="border-transparent bg-destructive/15 text-destructive"
      title={q.data.error ?? undefined}
    >
      down
    </Badge>
  )
}

function ModelCapsRow({ model }: { model: ModelOut }) {
  const queryClient = useQueryClient()
  const [ctx, setCtx] = useState(model.context_length?.toString() ?? "")
  const [output, setOutput] = useState(model.max_output_tokens?.toString() ?? "")

  const patch = useMutation({
    mutationFn: (body: ModelPatch) => api.patchModel(model.id, body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["upstreams"] })
      queryClient.invalidateQueries({ queryKey: ["models"] })
    },
    onError: (e: Error) => toast.error(e.message),
  })

  const toggleLevel = (level: (typeof REASONING_LEVELS)[number]) => {
    const next = new Set<string>(model.reasoning_levels)
    if (next.has(level)) next.delete(level)
    else next.add(level)
    patch.mutate({ reasoning_levels: REASONING_LEVELS.filter((l) => next.has(l)) })
  }

  const commitCtx = () => {
    const parsed = ctx.trim() === "" ? null : Number(ctx)
    if (parsed !== null && (!Number.isInteger(parsed) || parsed <= 0 || parsed > 2147483647)) {
      toast.error("Context length must be a positive integer")
      setCtx(model.context_length?.toString() ?? "")
      return
    }
    if (parsed !== null && model.max_output_tokens != null && parsed < model.max_output_tokens) {
      toast.error("Context length cannot be smaller than max output tokens")
      setCtx(model.context_length?.toString() ?? "")
      return
    }
    if (parsed !== (model.context_length ?? null)) patch.mutate({ context_length: parsed })
  }

  const commitOutput = () => {
    const parsed = output.trim() === "" ? null : Number(output)
    if (parsed !== null && (!Number.isInteger(parsed) || parsed <= 0 || parsed > 2147483647)) {
      toast.error("Max output tokens must be a positive integer")
      setOutput(model.max_output_tokens?.toString() ?? "")
      return
    }
    if (parsed !== null && model.context_length != null && parsed > model.context_length) {
      toast.error("Max output tokens cannot exceed context length")
      setOutput(model.max_output_tokens?.toString() ?? "")
      return
    }
    if (parsed !== (model.max_output_tokens ?? null)) patch.mutate({ max_output_tokens: parsed })
  }

  return (
    <div className="flex w-[calc(100vw-5rem)] flex-wrap items-center gap-x-6 gap-y-3 py-3 md:w-full">
      <div className="w-52 min-w-0 truncate font-medium" title={model.model_id}>
        {model.model_id}
      </div>
      <label className="flex items-center gap-2 text-sm text-muted-foreground">
        <Checkbox
          disabled={patch.isPending}
          checked={model.supports_vision}
          onCheckedChange={(c) => patch.mutate({ supports_vision: c === true })}
        />
        vision
      </label>
      <div className="flex flex-wrap items-center gap-3" role="group" aria-label="Supported thinking levels">
        {REASONING_LEVELS.map((level) => (
          <label key={level} className="flex items-center gap-1.5 text-sm text-muted-foreground">
            <Checkbox
              disabled={patch.isPending}
              checked={model.reasoning_levels.includes(level)}
              onCheckedChange={() => toggleLevel(level)}
            />
            {level}
          </label>
        ))}
      </div>
      <label className="flex items-center gap-2 text-sm text-muted-foreground">
        Context tokens
        <Input
          value={ctx}
          onChange={(e) => setCtx(e.target.value)}
          onBlur={commitCtx}
          onKeyDown={(e) => {
            if (e.key === "Enter") (e.target as HTMLInputElement).blur()
          }}
          placeholder="—"
          inputMode="numeric"
          className="h-9 w-32 text-base md:text-sm"
          disabled={patch.isPending}
        />
      </label>
      <label className="flex items-center gap-2 text-sm text-muted-foreground">
        Max output tokens
        <Input
          value={output}
          onChange={(e) => setOutput(e.target.value)}
          onBlur={commitOutput}
          onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur() }}
          placeholder="Unknown"
          inputMode="numeric"
          className="h-9 w-32 text-base md:text-sm"
          disabled={patch.isPending}
        />
      </label>
      <label className="flex items-center gap-2 text-sm text-muted-foreground">
        Tool calling
        <select
          className="h-9 rounded-md border border-input bg-background px-2 text-base text-foreground md:text-sm"
          value={model.supports_tools == null ? "unknown" : String(model.supports_tools)}
          disabled={patch.isPending}
          onChange={(e) => patch.mutate({ supports_tools: e.target.value === "unknown" ? null : e.target.value === "true" })}
        >
          <option value="unknown">Unknown</option>
          <option value="true">Supported</option>
          <option value="false">Unsupported</option>
        </select>
      </label>
      <span className="ml-auto text-xs text-muted-foreground">
        {model.discovered_at ? `discovered ${ago(model.discovered_at)}` : "manual"}
      </span>
      <ModelPrices
        key={`${model.id}:${model.input_price_per_million}:${model.cached_input_price_per_million}:${model.output_price_per_million}`}
        model={model}
      />
    </div>
  )
}

type DialogTarget = { mode: "create" } | { mode: "edit"; upstream: UpstreamOut } | null

function UpstreamDialog({ target, onClose }: { target: DialogTarget; onClose: () => void }) {
  const queryClient = useQueryClient()
  const editing = target?.mode === "edit" ? target.upstream : null

  const [name, setName] = useState("")
  const [baseUrl, setBaseUrl] = useState("")
  const [apiKey, setApiKey] = useState("")
  const [enabled, setEnabled] = useState(true)
  const [nativeTokenStream, setNativeTokenStream] = useState(false)

  useEffect(() => {
    if (!target) return
    setName(editing?.name ?? "")
    setBaseUrl(editing?.base_url ?? "")
    setApiKey("")
    setEnabled(editing?.enabled ?? true)
    setNativeTokenStream(editing?.native_token_stream ?? false)
  }, [target, editing])

  const mutation = useMutation({
    mutationFn: (input: { mode: "create"; body: UpstreamCreate } | { mode: "edit"; body: UpstreamPatch }) =>
      input.mode === "create" ? api.createUpstream(input.body) : api.updateUpstream(editing!.id, input.body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["upstreams"] })
      queryClient.invalidateQueries({ queryKey: ["models"] })
      toast.success(editing ? "Upstream updated" : "Upstream created")
      onClose()
    },
    onError: (e: Error) => toast.error(e.message),
  })

  const submit = () => {
    const url = baseUrl.trim().replace(/\/+$/, "")
    if (!name.trim() || !url) {
      toast.error("Name and base URL are required")
      return
    }
    const key = apiKey.trim()
    if (editing) {
      const body: UpstreamPatch = {
        name: name.trim(),
        base_url: url,
        enabled,
        native_token_stream: nativeTokenStream,
        ...(key ? { api_key: key } : {}),
      }
      mutation.mutate({ mode: "edit", body })
    } else {
      mutation.mutate({
        mode: "create",
        body: {
          name: name.trim(), base_url: url, api_key: key || null, enabled,
          native_token_stream: nativeTokenStream,
        },
      })
    }
  }

  return (
    <Dialog open={target !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{editing ? `Edit ${editing.name}` : "Add upstream"}</DialogTitle>
          <DialogDescription>
            An OpenAI-compatible inference server (vLLM, llama.cpp, Ollama, …).
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="up-name">Name</Label>
            <Input
              id="up-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="vllm-box"
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="up-url">Base URL</Label>
            <Input
              id="up-url"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="http://192.168.1.10:8000"
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="up-key">API key</Label>
            <Input
              id="up-key"
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder={editing?.has_api_key ? "unchanged — leave empty to keep" : "optional"}
            />
          </div>
          <div className="flex items-center gap-2">
            <Switch id="up-enabled" checked={enabled} onCheckedChange={setEnabled} />
            <Label htmlFor="up-enabled">Enabled</Label>
          </div>
          <div className="flex flex-col gap-1">
            <div className="flex items-center gap-2">
              <Switch
                id="up-token-stream"
                checked={nativeTokenStream}
                onCheckedChange={setNativeTokenStream}
              />
              <Label htmlFor="up-token-stream">Native token stream</Label>
            </div>
            <p className="text-xs text-muted-foreground">
              TensorFold-style servers: injects the exact token-stream option so
              live streams report tokens/second during a request.
            </p>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Saving…" : "Save"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export default function Upstreams() {
  const queryClient = useQueryClient()
  const q = useQuery({ queryKey: ["upstreams"], queryFn: () => api.listUpstreams() })

  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [dialogTarget, setDialogTarget] = useState<DialogTarget>(null)
  const [deleting, setDeleting] = useState<UpstreamOut | null>(null)

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["upstreams"] })
    queryClient.invalidateQueries({ queryKey: ["models"] })
  }

  const toggle = useMutation({
    mutationFn: (input: { id: string; enabled: boolean }) =>
      api.updateUpstream(input.id, { enabled: input.enabled }),
    onSuccess: (_d, v) => {
      invalidate()
      toast.success(v.enabled ? "Upstream enabled" : "Upstream disabled")
    },
    onError: (e: Error) => toast.error(e.message),
  })

  const discover = useMutation({
    mutationFn: (id: string) => api.discover(id),
    onSuccess: (r) => {
      invalidate()
      if (r.ok) {
        toast.success(
          `Discovery: ${r.added.length} added · ${r.updated.length} updated · ${r.removed.length} removed`,
        )
      } else {
        toast.error(`Discovery failed: ${r.error ?? "unknown error"}`)
      }
    },
    onError: (e: Error) => toast.error(e.message),
  })

  const remove = useMutation({
    mutationFn: (id: string) => api.deleteUpstream(id),
    onSuccess: () => {
      invalidate()
      setDeleting(null)
      toast.success("Upstream deleted")
    },
    onError: (e: Error) => toast.error(e.message),
  })

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Upstreams</h1>
          <p className="text-sm text-muted-foreground">Registered inference servers and their model catalogs. Limits and capabilities are advertised to connected agents.</p>
        </div>
        <Button onClick={() => setDialogTarget({ mode: "create" })}>
          <Plus /> Add upstream
        </Button>
      </div>

      {q.isError && <p className="text-sm text-destructive">Failed to load upstreams: {q.error.message}</p>}

      <div className="rounded-xl border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-8" />
              <TableHead>Name</TableHead>
              <TableHead>Base URL</TableHead>
              <TableHead className="text-right">Models</TableHead>
              <TableHead>Health</TableHead>
              <TableHead>Enabled</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {q.isPending && (
              <TableRow>
                <TableCell colSpan={7}>
                  <Skeleton className="h-8 w-full" />
                </TableCell>
              </TableRow>
            )}
            {!q.isPending && (q.data?.length ?? 0) === 0 && !q.isError && (
              <TableRow>
                <TableCell colSpan={7} className="py-10 text-center text-sm text-muted-foreground">
                  No upstreams yet — add your first inference server.
                </TableCell>
              </TableRow>
            )}
            {(q.data ?? []).map((u) => {
              const expanded = expandedId === u.id
              return (
                <Fragment key={u.id}>
                  <TableRow>
                    <TableCell>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="size-7"
                        aria-label={expanded ? "Collapse models" : "Expand models"}
                        onClick={() => setExpandedId(expanded ? null : u.id)}
                      >
                        <ChevronRight
                          className={`transition-transform ${expanded ? "rotate-90" : ""}`}
                        />
                      </Button>
                    </TableCell>
                    <TableCell className="font-medium">
                      {u.name}
                      {u.has_api_key && (
                        <span className="ml-2 text-xs text-muted-foreground">key</span>
                      )}
                    </TableCell>
                    <TableCell className="max-w-64 truncate text-muted-foreground" title={u.base_url}>
                      {u.base_url}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{u.models.length}</TableCell>
                    <TableCell>
                      <HealthChip upstreamId={u.id} />
                    </TableCell>
                    <TableCell>
                      <Switch
                        checked={u.enabled}
                        disabled={toggle.isPending}
                        onCheckedChange={(enabled) => toggle.mutate({ id: u.id, enabled })}
                      />
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center justify-end gap-1">
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={discover.isPending && discover.variables === u.id}
                          onClick={() => discover.mutate(u.id)}
                        >
                          <RefreshCw /> Discover
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon"
                          className="size-8"
                          aria-label="Edit"
                          onClick={() => setDialogTarget({ mode: "edit", upstream: u })}
                        >
                          <Pencil />
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon"
                          className="size-8 text-destructive"
                          aria-label="Delete"
                          onClick={() => setDeleting(u)}
                        >
                          <Trash2 />
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                  {expanded && (
                    <TableRow className="bg-muted/30 hover:bg-muted/30">
                      <TableCell colSpan={7} className="p-0">
                        {u.models.length === 0 ? (
                          <p className="px-6 py-4 text-sm text-muted-foreground">
                            No models yet — run Discover to populate the catalog.
                          </p>
                        ) : (
                          <div className="px-6 py-3">
                            <div className="flex flex-col divide-y divide-border/60">
                              {u.models.map((m) => (
                                <ModelCapsRow key={`${m.id}:${m.context_length}:${m.max_output_tokens}`} model={m} />
                              ))}
                            </div>
                          </div>
                        )}
                      </TableCell>
                    </TableRow>
                  )}
                </Fragment>
              )
            })}
          </TableBody>
        </Table>
      </div>

      <UpstreamDialog target={dialogTarget} onClose={() => setDialogTarget(null)} />

      <Dialog open={deleting !== null} onOpenChange={(open) => !open && setDeleting(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete “{deleting?.name}”?</DialogTitle>
            <DialogDescription>
              Its {(deleting?.models.length ?? 0)} catalog models will be removed. Past request logs are
              kept, still attributed to this upstream by name.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleting(null)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={remove.isPending}
              onClick={() => deleting && remove.mutate(deleting.id)}
            >
              Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
