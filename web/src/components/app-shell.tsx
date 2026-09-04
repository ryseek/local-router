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
    <div className="flex min-h-screen bg-background text-foreground">
      <aside className="flex w-56 shrink-0 flex-col border-r bg-card/40">
        <div className="flex items-center gap-2 px-4 py-5 text-sm font-semibold tracking-tight">
          <span className="size-2 rounded-full bg-emerald-400" aria-hidden />
          local-router
        </div>
        <nav className="flex flex-col gap-1 px-2 pb-4 text-sm">
          {links.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-2 rounded-md px-2.5 py-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground",
                  isActive && "bg-accent font-medium text-foreground",
                )
              }
            >
              <Icon className="size-4" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto px-4 py-4 text-xs text-muted-foreground">OpenAI-compatible router</div>
      </aside>
      <main className="min-w-0 flex-1 p-6">
        <Outlet />
      </main>
    </div>
  )
}
