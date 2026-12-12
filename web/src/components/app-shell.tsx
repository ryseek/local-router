import { useState } from "react"
import { NavLink, Outlet } from "react-router"
import { Activity, Boxes, LayoutDashboard, Moon, Server, Sun, Waypoints } from "lucide-react"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"

const links = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/requests", label: "Requests", icon: Activity },
  { to: "/upstreams", label: "Upstreams", icon: Server },
  { to: "/models", label: "Models", icon: Boxes },
]

export function AppShell() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"))

  function switchTheme() {
    document.documentElement.classList.toggle("dark", !dark)
    setDark(!dark)
    try { localStorage.setItem("local-router-theme", dark ? "light" : "dark") } catch { /* Session only */ }
  }

  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground md:flex-row">
      <aside className="flex shrink-0 items-center justify-between gap-2 border-b bg-card px-3 py-2 md:sticky md:top-0 md:h-screen md:w-[68px] md:flex-col md:justify-start md:gap-8 md:border-r md:border-b-0 md:px-2 md:py-6">
        <div className="flex items-center gap-2 font-semibold tracking-tight text-chart-2" title="local-router">
          <Waypoints className="size-6" />
          <span className="text-sm text-foreground max-[430px]:sr-only md:sr-only">local-router</span>
        </div>
        <nav className="flex items-center gap-1 md:flex-col md:gap-2" aria-label="Primary">
          {links.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              aria-label={label}
              className={({ isActive }) => cn(
                "group relative grid size-11 place-items-center rounded-lg text-muted-foreground transition-colors hover:bg-accent hover:text-foreground",
                isActive && "bg-chart-2/10 text-chart-2",
              )}
            >
              <Icon className="size-[19px]" />
              <span aria-hidden className="pointer-events-none absolute left-full z-30 ml-2 hidden rounded-md border bg-popover px-2.5 py-1.5 text-xs text-popover-foreground shadow-sm md:group-hover:block md:group-focus-visible:block">{label}</span>
            </NavLink>
          ))}
        </nav>
        <Button size="icon" variant="ghost" className="text-muted-foreground md:mt-auto" onClick={switchTheme}
          aria-label={dark ? "Use light theme" : "Use dark theme"}>
          {dark ? <Sun /> : <Moon />}
        </Button>
      </aside>
      <main className="min-w-0 flex-1 p-4 sm:p-6 lg:p-8">
        {import.meta.env.MODE === "demo" && (
          <div className="mx-auto mb-5 flex max-w-screen-2xl flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <strong className="font-medium text-chart-2">Interactive demo</strong>
            <span>Sample data. Reload to reset changes.</span>
            <a className="ml-auto underline underline-offset-4 hover:text-foreground" href="https://github.com/ryseek/local-router">View on GitHub ↗</a>
          </div>
        )}
        <Outlet />
      </main>
    </div>
  )
}
