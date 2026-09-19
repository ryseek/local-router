import type { Outcome } from "@/lib/api"
import { Badge } from "@/components/ui/badge"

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
