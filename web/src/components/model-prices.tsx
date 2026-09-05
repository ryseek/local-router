import { useState, type FormEvent } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { api, type ModelOut, type ModelPatch } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

const PRICES = [
  ["input_price_per_million", "Read"],
  ["cached_input_price_per_million", "Cached read"],
  ["output_price_per_million", "Output"],
] as const

export function ModelPrices({ model }: { model: ModelOut }) {
  const queryClient = useQueryClient()
  const [values, setValues] = useState(() => PRICES.map(([field]) => model[field]?.toString() ?? ""))
  const [error, setError] = useState<string | null>(null)
  const dirty = PRICES.some(([field], i) => values[i] !== (model[field]?.toString() ?? ""))
  const mutation = useMutation({
    mutationFn: (body: ModelPatch) => api.patchModel(model.id, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["upstreams"] })
      void queryClient.invalidateQueries({ queryKey: ["models"] })
      void queryClient.invalidateQueries({ queryKey: ["stats", "savings"] })
      toast.success("Comparison prices saved")
    },
    onError: (e: Error) => setError(e.message),
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const prices = values.map((value) => value.trim() === "" ? null : Number(value))
    if (prices.some((value) => value !== null && (!Number.isFinite(value) || value < 0 || value > 9999999999))) {
      setError("Enter a price from 0 to 9,999,999,999 for each token type.")
      return
    }
    if (prices.some((value) => value === null) && prices.some((value) => value !== null)) {
      setError("Enter all three prices, using 0 for free tokens. Clear all three to disable this estimate.")
      return
    }
    setError(null)
    mutation.mutate(Object.fromEntries(PRICES.map(([field], i) => [field, prices[i]])))
  }

  return (
    <form onSubmit={submit} className="w-full border-t pt-4 whitespace-normal" aria-label={`Comparison prices for ${model.model_id}`}>
      <fieldset disabled={mutation.isPending} aria-describedby={`prices-help-${model.id}`}>
        <legend className="text-sm font-medium">Savings comparison · USD per million tokens</legend>
        <p id={`prices-help-${model.id}`} className="mt-1 text-xs leading-relaxed text-muted-foreground">
          Set the cloud prices to compare with local usage. Read excludes cached tokens. Current prices apply to past requests too.
          Leave all three blank to disable; use 0 for free tokens.
        </p>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          {PRICES.map(([field, label], i) => (
            <label key={field} className="flex w-36 flex-col gap-1.5 text-sm text-muted-foreground">
              {label}
              <Input
                type="number"
                min="0"
                max="9999999999"
                step="0.00000001"
                inputMode="decimal"
                placeholder="Not set"
                value={values[i]}
                onChange={(event) => { setValues((old) => old.map((value, j) => j === i ? event.target.value : value)); setError(null) }}
                className="text-base text-foreground md:text-sm"
              />
            </label>
          ))}
          <Button type="submit" variant="outline" disabled={!dirty || mutation.isPending}>
            {mutation.isPending ? "Saving…" : "Save prices"}
          </Button>
        </div>
      </fieldset>
      {error && <p className="mt-2 text-sm text-destructive" role="alert">{error}</p>}
    </form>
  )
}
