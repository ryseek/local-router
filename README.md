# local-router

A self-hosted LLM gateway for vLLM, llama.cpp, Ollama, and other OpenAI-compatible servers. Point your apps at one URL and choose a model by name.

Watch live streams and [replay the last 20](docs/reference.md#live-streaming-activity), even when they finish between dashboard updates. Compare time to first token, decode speed, and prompt cache reuse.

**[Try the interactive demo](https://ryseek.github.io/local-router/)** · [Usage history](https://ryseek.github.io/local-router/#/requests) · [Gateway reference](docs/reference.md)

[![Live request inspector with a completed stream ready for slow-motion replay](docs/images/dashboard.png)](https://ryseek.github.io/local-router/)

## Run locally

You’ll need Docker Compose and a running inference server.

```sh
git clone https://github.com/ryseek/local-router.git
cd local-router
docker compose up --build -d
```

1. Open [Upstreams](http://127.0.0.1:8000/upstreams) and click **Add upstream**.
2. Enter a name and a server URL **without** `/v1`. For a server on the Docker host, try `http://host.docker.internal:8001`. The port must be reachable from the container.
3. Click **Save**, then **Discover**. Choose a model ID from [Models](http://127.0.0.1:8000/models).

Set your client’s OpenAI base URL to **`http://127.0.0.1:8000/v1`**. The gateway supports Chat Completions, Responses, and model listing. Servers sharing a model ID take turns handling requests. Failed requests aren’t retried.

> **Keep it private.** There’s no built-in authentication. Compose binds to localhost. Protect the UI and API before sharing access. [What gets stored](docs/reference.md#storage-and-access)

<details>
<summary>See the usage dashboard</summary>

[![Sample usage history with a year of daily token counts, success rate, and latency](docs/images/usage.png)](https://ryseek.github.io/local-router/#/requests)

</details>

[Development](docs/development.md) · [MIT license](LICENSE)
