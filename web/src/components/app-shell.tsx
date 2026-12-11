import { NavLink, Outlet } from "react-router"
import { Boxes, LayoutDashboard, Activity, Server } from "lucide-react"
import { cn } from "@/lib/utils"

const links = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/requests", label: "Requests", icon: Activity },
  { to: "/upstreams", label: "Upstreams", icon: Server },
  { to: "/models", label: "Models", icon: Boxes },
]

export function AppShell() {
  return (
    <div className="flex min-h-screen flex-col md:flex-row bg-background text-foreground">
      <aside className="flex shrink-0 flex-col border-b bg-card/40 md:w-48 md:border-r md:border-b-0">
        <div className="flex items-center gap-2 px-4 py-5 text-sm font-semibold tracking-tight">
          <span className="size-2 rounded-full bg-emerald-400" aria-hidden />
          local-router
        </div>
        {import.meta.env.MODE === "demo" && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 pb-4 text-xs text-muted-foreground">
            <strong className="font-medium text-emerald-400">Interactive demo</strong>
            <span>Sample data. Reload to reset changes.</span>
            <a className="underline underline-offset-4 hover:text-foreground" href="https://github.com/ryseek/local-router">View on GitHub ↗</a>
          </div>
        )}
        <nav className="grid grid-cols-4 gap-1 px-2 pb-3 text-sm md:flex md:flex-col">
          {links.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                cn(
                  "flex min-h-10 items-center justify-center gap-2 rounded-md px-2.5 py-2 md:justify-start text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground",
                  isActive && "bg-accent font-medium text-foreground",
                )
              }
            >
              <Icon className="hidden size-4 shrink-0 sm:block" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto hidden px-4 py-4 md:block text-xs text-muted-foreground">OpenAI-compatible router</div>
      </aside>
      <main className="min-w-0 flex-1 p-4 sm:p-6 lg:p-8">
        <Outlet />
      </main>
    </div>
  )
}
