/** Display formatters shared by dashboard, tables and charts. */

const EMPTY = "—"

/** Duration in milliseconds: "812 ms", "1.5 s", "3.2 min"; null → "—". */
export function ms(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return EMPTY
  const v = Math.round(value)
  const a = Math.abs(v)
  if (a < 1_000) return `${v} ms`
  if (a < 60_000) return `${(v / 1_000).toFixed(1)} s`
  return `${(v / 60_000).toFixed(1)} min`
}

/** Token throughput: "23.4 tok/s"; null → "—". */
export function tokPerSec(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return EMPTY
  return `${value.toFixed(1)} tok/s`
}

/** Compact integer: 999 → "999", 1_500 → "1.5k", 2_500_000 → "2.5M"; null → "—". */
export function int(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return EMPTY
  const v = Math.round(value)
  const a = Math.abs(v)
  if (a >= 1_000_000) return `${(v / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`
  if (a >= 1_000) return `${(v / 1_000).toFixed(1).replace(/\.0$/, "")}k`
  return String(v)
}

/** Relative age of an ISO timestamp: "just now", "5m ago", "3h ago", "12d ago", else "2026-08-12". */
export function ago(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return EMPTY
  const t = new Date(iso)
  if (Number.isNaN(t.getTime())) return EMPTY
  const diff = now.getTime() - t.getTime()
  if (diff < 45_000) return "just now"
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)}m ago`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)}h ago`
  if (diff < 30 * 86_400_000) return `${Math.floor(diff / 86_400_000)}d ago`
  return (
    `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}` +
    `-${String(t.getDate()).padStart(2, "0")}`
  )
}
