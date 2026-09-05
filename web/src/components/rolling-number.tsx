import { useEffect, useRef } from "react"

/** Roll only changed digits toward the latest received value. No extrapolation. */
export function RollingNumber({ value, animate }: { value: number; animate: boolean }) {
  const element = useRef<HTMLSpanElement>(null)
  const previous = useRef(value)
  const formatted = value.toLocaleString("en-US")

  useEffect(() => {
    const before = previous.current.toLocaleString("en-US")
    const increasing = value > previous.current
    previous.current = value
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)")
    if (!animate || reduced.matches || before === formatted) return

    const animations: Animation[] = []
    element.current?.querySelectorAll<HTMLElement>(".rolling-digit").forEach((digit) => {
      const place = Number(digit.dataset.place)
      const oldValue = before.at(-place - 1)
      const current = digit.querySelector<HTMLElement>(".rolling-digit-current")!
      const old = digit.querySelector<HTMLElement>(".rolling-digit-previous")!
      if (oldValue == null || !/\d/.test(oldValue) || oldValue === current.textContent) return
      old.textContent = oldValue
      if (typeof current.animate !== "function") return
      const direction = increasing ? 1 : -1
      const timing = { duration: 360, easing: "cubic-bezier(0.16, 1, 0.3, 1)" }
      animations.push(
        old.animate([
          { transform: "translateY(0)", opacity: 1 },
          { transform: `translateY(${-direction * 100}%)`, opacity: 1 },
        ], timing),
        current.animate([
          { transform: `translateY(${direction * 100}%)` },
          { transform: "translateY(0)" },
        ], timing),
      )
    })
    const stop = () => animations.forEach((animation) => animation.cancel())
    reduced.addEventListener("change", stop)
    return () => {
      stop()
      reduced.removeEventListener("change", stop)
    }
  }, [value, formatted, animate])

  return (
    <span ref={element} className="rolling-number tabular-nums">
      <span className="sr-only">{formatted}</span>
      <span aria-hidden="true" className="inline-flex">
        {[...formatted].map((character, index) => {
          const place = formatted.length - index - 1
          return /\d/.test(character) ? (
            <span key={place} className="rolling-digit" data-place={place}>
              <span className="rolling-digit-previous" />
              <span className="rolling-digit-current">{character}</span>
            </span>
          ) : <span key={place}>{character}</span>
        })}
      </span>
    </span>
  )
}
