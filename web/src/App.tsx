import { createBrowserRouter, createHashRouter, RouterProvider } from "react-router"
import { AppShell } from "@/components/app-shell"
import { Toaster } from "@/components/ui/sonner"
import Dashboard from "@/pages/Dashboard"
import Models from "@/pages/Models"
import Requests from "@/pages/Requests"
import Upstreams from "@/pages/Upstreams"

const createRouter = import.meta.env.MODE === "demo" ? createHashRouter : createBrowserRouter
const router = createRouter([
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <Dashboard /> },
      { path: "requests", element: <Requests /> },
      { path: "upstreams", element: <Upstreams /> },
      { path: "models", element: <Models /> },
    ],
  },
])

export default function App() {
  return (
    <>
      <RouterProvider router={router} />
      <Toaster position="bottom-right" />
    </>
  )
}
