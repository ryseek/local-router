import { describe, expect, it } from "vitest"
import { ago, int, ms, tokPerSec } from "./format"

describe("ms", () => {
  it("renders raw milliseconds below one second", () => {
    expect(ms(0)).toBe("0 ms")
    expect(ms(812)).toBe("812 ms")
    expect(ms(999)).toBe("999 ms")
    expect(ms(999.6)).toBe("1.0 s")
  })
  it("renders seconds below one minute", () => {
    expect(ms(1_000)).toBe("1.0 s")
    expect(ms(1_540)).toBe("1.5 s")
    expect(ms(59_999)).toBe("60.0 s")
  })
  it("renders minutes at or above one minute", () => {
    expect(ms(60_000)).toBe("1.0 min")
    expect(ms(190_000)).toBe("3.2 min")
  })
  it("renders null/undefined/NaN as em dash", () => {
    expect(ms(null)).toBe("—")
    expect(ms(undefined)).toBe("—")
    expect(ms(NaN)).toBe("—")
  })
})

describe("tokPerSec", () => {
  it("formats throughput with one decimal", () => {
    expect(tokPerSec(20)).toBe("20.0 tok/s")
    expect(tokPerSec(20.24)).toBe("20.2 tok/s")
    expect(tokPerSec(0)).toBe("0.0 tok/s")
  })
  it("renders missing values as em dash", () => {
    expect(tokPerSec(null)).toBe("—")
    expect(tokPerSec(undefined)).toBe("—")
  })
})

describe("int", () => {
  it("prints small numbers as-is", () => {
    expect(int(0)).toBe("0")
    expect(int(999)).toBe("999")
    expect(int(-42)).toBe("-42")
  })
  it("compacts thousands with k", () => {
    expect(int(1_000)).toBe("1k")
    expect(int(1_500)).toBe("1.5k")
    expect(int(1_234)).toBe("1.2k")
    expect(int(-12_500)).toBe("-12.5k")
  })
  it("compacts millions with M", () => {
    expect(int(1_000_000)).toBe("1M")
    expect(int(2_500_000)).toBe("2.5M")
    expect(int(999_999)).toBe("1000k")
  })
  it("uses the usage dashboard's units for large token totals", () => {
    expect(int(1_000_000_000)).toBe("1.00B")
    expect(int(12_345_900_000)).toBe("12.35B")
    expect(int(1_250_000_000_000)).toBe("1.25T")
  })
  it("renders missing values as em dash", () => {
    expect(int(null)).toBe("—")
    expect(int(undefined)).toBe("—")
  })
})

describe("ago", () => {
  const now = new Date("2026-09-04T12:00:00Z")

  it("treats recent timestamps as just now", () => {
    expect(ago("2026-09-04T11:59:40Z", now)).toBe("just now")
  })
  it("renders minutes, hours and days", () => {
    expect(ago("2026-09-04T11:55:00Z", now)).toBe("5m ago")
    expect(ago("2026-09-04T09:00:00Z", now)).toBe("3h ago")
    expect(ago("2026-09-01T12:00:00Z", now)).toBe("3d ago")
  })
  it("falls back to a date beyond 30 days", () => {
    expect(ago("2026-08-01T12:00:00Z", now)).toBe("2026-08-01")
  })
  it("renders null/empty/invalid as em dash", () => {
    expect(ago(null)).toBe("—")
    expect(ago("")).toBe("—")
    expect(ago("not-a-date", now)).toBe("—")
  })
})
