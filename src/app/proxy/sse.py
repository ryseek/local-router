"""Chunk-boundary-safe SSE scanning + metric adapters (chat / responses).

Feed raw upstream bytes as they arrive; unterminated lines and even split
multi-byte characters are held in buffers until complete. `first_data_at` is
a line-shape observation (first `data:` line with a non-empty payload) so an
unparseable payload still marks time-to-first-token; `:`-comment keepalives
never count.
"""

from __future__ import annotations

import codecs
import dataclasses
import json
import time
from typing import Any, Callable

ADAPTERS = ("chat", "responses")


@dataclasses.dataclass(frozen=True)
class SseMetrics:
    first_data_at: float | None
    usage: dict[str, int | None] | None  # normalized; None when never seen
    completion_text: str


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    return None


def _reasoning(raw: dict, details_key: str) -> int | None:
    details = raw.get(details_key)
    return _as_int(details.get("reasoning_tokens")) if isinstance(details, dict) else None


def _normalize_chat(raw: dict) -> dict[str, int | None] | None:
    out = {
        "prompt_tokens": _as_int(raw.get("prompt_tokens")),
        "completion_tokens": _as_int(raw.get("completion_tokens")),
        "reasoning_tokens": _reasoning(raw, "completion_tokens_details"),
    }
    return out if any(v is not None for v in out.values()) else None


def _normalize_responses(raw: dict) -> dict[str, int | None] | None:
    out = {
        "prompt_tokens": _as_int(raw.get("input_tokens")),
        "completion_tokens": _as_int(raw.get("output_tokens")),
        "reasoning_tokens": _reasoning(raw, "output_tokens_details"),
    }
    return out if any(v is not None for v in out.values()) else None


def normalize_usage(raw: dict, adapter: str) -> dict[str, int | None] | None:
    """Normalize a raw upstream usage object to {prompt,completion,reasoning}_tokens."""
    return (_normalize_chat if adapter == "chat" else _normalize_responses)(raw)


class SseScanner:
    """Incremental SSE scanner; call `feed()` with raw bytes, `metrics()` anytime."""

    def __init__(self, adapter: str, clock: Callable[[], float] = time.monotonic) -> None:
        if adapter not in ADAPTERS:
            raise ValueError(f"unknown SSE adapter: {adapter}")
        self._adapter = adapter
        self._clock = clock
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._buf = ""
        self._data_lines: list[str] = []
        self._first_data_at: float | None = None
        self._usage: dict | None = None  # last non-null usage wins (raw form)
        self._text: list[str] = []

    def feed(self, data: bytes) -> None:
        self._buf += self._decoder.decode(data)
        while True:
            nl = self._buf.find("\n")
            if nl < 0:
                break
            line, self._buf = self._buf[:nl], self._buf[nl + 1 :]
            self._line(line[:-1] if line.endswith("\r") else line)

    def metrics(self) -> SseMetrics:
        # A stream may end without a trailing newline / blank line: flush tails.
        if self._buf:
            tail, self._buf = self._buf, ""
            self._line(tail[:-1] if tail.endswith("\r") else tail)
        self._flush()
        usage = normalize_usage(self._usage, self._adapter) if self._usage else None
        return SseMetrics(self._first_data_at, usage, "".join(self._text))

    # -- internals ---------------------------------------------------------

    def _line(self, line: str) -> None:
        if line == "":
            self._flush()
        elif line.startswith(":"):
            return  # keepalive comment — never counts as data
        elif line.startswith("data:"):
            payload = line[5:]
            if payload.startswith(" "):
                payload = payload[1:]
            if not payload:
                return
            if self._first_data_at is None:
                self._first_data_at = self._clock()  # line-shape check only
            self._data_lines.append(payload)
        # event:/id:/retry: fields carry nothing the adapters need

    def _flush(self) -> None:
        if self._data_lines:
            payload, self._data_lines = "\n".join(self._data_lines), []
            self._event(payload)

    def _event(self, payload: str) -> None:
        if payload == "[DONE]":
            return
        try:
            obj = json.loads(payload)
        except ValueError:
            return
        if not isinstance(obj, dict):
            return
        if self._adapter == "chat":
            usage = obj.get("usage")
            if isinstance(usage, dict):
                self._usage = usage
            choices = obj.get("choices")
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                delta = choices[0].get("delta")
                if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                    self._text.append(delta["content"])
        else:
            event_type = obj.get("type")
            if event_type == "response.output_text.delta":
                delta = obj.get("delta")
                if isinstance(delta, str):
                    self._text.append(delta)
            elif event_type == "response.completed":
                usage = obj.get("usage")
                if not isinstance(usage, dict):
                    response = obj.get("response")
                    usage = response.get("usage") if isinstance(response, dict) else None
                if isinstance(usage, dict):
                    self._usage = usage
