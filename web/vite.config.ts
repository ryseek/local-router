import path from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

export default defineConfig(({ mode, command }) => {
  const demo = mode === "demo"
  return {
    base: demo ? "./" : "/",
    plugins: [
      react(),
      tailwindcss(),
      demo && command === "build" && {
        name: "offline-demo",
        transformIndexHtml(html: string) {
          return html.replace("<title>local-router</title>", `
    <meta http-equiv="Content-Security-Policy" content="connect-src 'none'; form-action 'none'; base-uri 'none'" />
    <title>local-router demo</title>`)
        },
      },
    ],
    resolve: {
      alias: { "@": path.resolve(import.meta.dirname, "./src") },
    },
    server: {
      proxy: demo ? undefined : {
        "/api": "http://127.0.0.1:8000",
        "/v1": "http://127.0.0.1:8000",
      },
    },
    build: { outDir: demo ? "dist-demo" : "dist" },
  }
})
