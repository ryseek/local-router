# Development

Use Docker Compose, uv, Python 3.12 or 3.13, and Node.js 22.12+.
Run these commands from the repository root with the production stack stopped
so ports 5432 and 8000 are available.

```sh
make setup
make db-test
make cov
make migrate
make dev
```

In another terminal, run `make web-dev`. Open [the UI](http://localhost:5173).
Vite forwards `/api` and `/v1` to FastAPI on port 8000. See the
[API schema](http://127.0.0.1:8000/docs) for the admin and statistics endpoints.

Tests clear the tables in `router_test` before each case. Use a disposable
database if overriding `TEST_DB`.

## Try the gateway without a GPU

With the API running on the host, start the included fake server in a separate
terminal.

```sh
uv run python scripts/demo_upstream.py
```

Register `http://127.0.0.1:9999` under **Upstreams** and click **Discover**.
This address works when both processes run directly on the host.

```sh
curl -N http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"demo-model","stream":true,"messages":[{"role":"user","content":"Hello"}]}'
```

Open **Dashboard → Recent requests** and select **Replay**. This upstream
reports final usage, so the timeline shows output events. Open
**Requests → Log** to inspect the completed request's summary.

## Frontend and static demo

```sh
cd web
npm run lint
npm test -- --run
npm run build
npm run demo
```

The regular build goes to `web/dist`. The demo uses the same components with
generated traffic, simulated discovery, and in-memory edits. Reload to reset.
It never connects to an inference server.

Run `npm run build:demo` from `web/` to build `web/dist-demo`. Serve that
directory with a static HTTP server. Hash routes keep deep links working
under the GitHub Pages project path. The [workflow](../.github/workflows/checks.yml)
publishes only this directory after both test jobs pass on `main`.

On `ryseek/local-router`, the **production/deploy** commit status tracks the
maintainer’s live instance separately from the Pages demo. The workflow marks
the release as waiting. The deployment controller reports the build and rollout,
then verifies the running image and API before marking the commit successful.
Forks skip this integration.
