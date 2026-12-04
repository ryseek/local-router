"""Chunk-boundary-safe SSE scanning + metric adapters (chat / responses).

Feed raw upstream bytes as they arrive; unterminated lines and even split
multi-byte characters are held in buffers until complete. `first_data_at` is
a line-shape observation (first `data:` line with a non-empty payload) so an
unparseable payload still marks first data. `first_token_at` only counts
generated output and drives TTFT/rates; metadata and keepalives never count.
"""

from __future__ import annotations

import codecs
import dataclasses
import json
import math
import time
from typing import Any, Callable

ADAPTERS = ("chat", "responses")


@dataclasses.dataclass(frozen=True)
class SseMetrics:
    first_data_at: float | None
    first_token_at: float | None
    usage: dict[str, int | None] | None  # normalized; None when never seen
    completion_text: str


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return int(value)
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    return None


def _reasoning(raw: dict, details_key: str) -> int | None:
    details = raw.get(details_key)
    return _as_int(details.get("reasoning_tokens")) if isinstance(details, dict) else None


def _cache_tokens(raw: dict, prompt_key: str, details_key: str) -> int | None:
    # Missing details are unknown, never evidence of a cache miss. Only
    # upstream prompt counts can validate a cache count (not local estimates).
    details = raw.get(details_key)
    value = details.get("cached_tokens") if isinstance(details, dict) else None
    cached = _as_int(value)
    prompt = _as_int(raw.get(prompt_key))
    if cached is None or prompt is None or not 0 <= cached <= prompt:
        return None
    if isinstance(value, float) and value != cached:
        return None
    return cached


def _normalize_chat(raw: dict) -> dict[str, int | None] | None:
    out = {
        "prompt_tokens": _as_int(raw.get("prompt_tokens")),
        "cached_prompt_tokens": _cache_tokens(raw, "prompt_tokens", "prompt_tokens_details"),
        "completion_tokens": _as_int(raw.get("completion_tokens")),
        "reasoning_tokens": _reasoning(raw, "completion_tokens_details"),
    }
    return out if any(v is not None for v in out.values()) else None


def _normalize_responses(raw: dict) -> dict[str, int | None] | None:
    out = {
        "prompt_tokens": _as_int(raw.get("input_tokens")),
        "cached_prompt_tokens": _cache_tokens(raw, "input_tokens", "input_tokens_details"),
        "completion_tokens": _as_int(raw.get("output_tokens")),
        "reasoning_tokens": _reasoning(raw, "output_tokens_details"),
    }
    return out if any(v is not None for v in out.values()) else None


def normalize_usage(raw: dict, adapter: str) -> dict[str, int | None] | None:
    """Normalize upstream token counts and explicitly reported prompt cache usage."""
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
        self._first_token_at: float | None = None
        self.output_events = 0
        self._output_tokens: int | None = None
        self._choice_tokens: dict[int, int] = {}
        self._has_live_usage = False
        self._event_at: float | None = None
        self._usage: dict | None = None  # last non-null usage wins (raw form)
        self._text: list[str] = []
        self._stream_finished = False

    @property
    def first_token_at(self) -> float | None:
        """Non-flushing observation: safe while an SSE event is incomplete."""
        return self._first_token_at

    @property
    def output_tokens(self) -> int | None:
        """Latest upstream count; reading it never flushes an incomplete event."""
        return self._output_tokens

    @property
    def has_live_usage(self) -> bool:
        return self._has_live_usage

    @property
    def stream_finished(self) -> bool:
        """The upstream declared a logical end (finish_reason / response.completed)."""
        return self._stream_finished

    def _record_usage(self, usage: dict, choices: Any = None) -> None:
        self._usage = usage
        count = usage.get("completion_tokens" if self._adapter == "chat" else "output_tokens")
        # Live counters must be actual whole token counts, never estimates or
        # coercions of malformed upstream values. Missing usage retains the
        # last reported count (including a legitimate zero).
        if type(count) is not int or count < 0:
            return
        if self._adapter == "chat" and isinstance(choices, list) and len(choices) == 1:
            choice = choices[0]
            index = choice.get("index", 0) if isinstance(choice, dict) else None
            if type(index) is not int or index < 0:
                return
            # vLLM reports cumulative usage per choice on ordinary chunks;
            # interleaved choices must be summed, not counted as increments.
            self._choice_tokens[index] = count
            self._has_live_usage = True
            count = sum(self._choice_tokens.values())
            self._usage = {**usage, "completion_tokens": count}
        self._output_tokens = count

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
        return SseMetrics(self._first_data_at, self._first_token_at, usage, "".join(self._text))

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
            if not self._data_lines:
                self._event_at = self._clock()
            if self._first_data_at is None:
                self._first_data_at = self._event_at
            self._data_lines.append(payload)
        # event:/id:/retry: fields carry nothing the adapters need

    def _flush(self) -> None:
        if self._data_lines:
            payload, self._data_lines = "\n".join(self._data_lines), []
            self._event(payload)

    def _mark_token(self) -> None:
        self.output_events += 1
        if self._first_token_at is None:
            self._first_token_at = self._event_at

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
            # TensorFold-family streams anchor every ordinary chunk with the
            # cumulative count of engine-committed tokens. Same strictness as
            # usage records: whole non-negative ints only, never coerced. A
            # usage dict in this or any later event stays authoritative.
            anchor = obj.get("tensorfold_stream")
            if isinstance(anchor, dict):
                count = anchor.get("token_count")
                if type(count) is int and count >= 0:
                    self._output_tokens = count
                    self._has_live_usage = True
            usage = obj.get("usage")
            choices = obj.get("choices")
            if isinstance(usage, dict):
                self._record_usage(usage, choices)
            if isinstance(choices, list) and any(
                isinstance(choice, dict) and choice.get("finish_reason") is not None
                for choice in choices
            ):
                self._stream_finished = True
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                delta = choices[0].get("delta")
                if isinstance(delta, dict):
                    generated = [delta.get(k) for k in
                                 ("content", "reasoning_content", "reasoning", "refusal")]
                    calls = delta.get("tool_calls") or []
                    if isinstance(calls, list):
                        for call in calls:
                            fn = call.get("function") if isinstance(call, dict) else None
                            if isinstance(fn, dict):
                                generated.extend([fn.get("name"), fn.get("arguments")])
                    fn = delta.get("function_call")
                    if isinstance(fn, dict):
                        generated.extend([fn.get("name"), fn.get("arguments")])
                    if any(isinstance(value, str) and value for value in generated):
                        self._mark_token()
                    if isinstance(delta.get("content"), str):
                        self._text.append(delta["content"])
        else:
            event_type = obj.get("type")
            if event_type in {
                "response.output_text.delta", "response.reasoning_text.delta",
                "response.reasoning_summary_text.delta", "response.refusal.delta",
                "response.function_call_arguments.delta",
            } and isinstance(obj.get("delta"), str) and obj["delta"]:
                self._mark_token()
            if event_type == "response.output_text.delta":
                delta = obj.get("delta")
                if isinstance(delta, str):
                    self._text.append(delta)
            elif event_type == "response.completed":
                self._stream_finished = True
                usage = obj.get("usage")
                if not isinstance(usage, dict):
                    response = obj.get("response")
                    usage = response.get("usage") if isinstance(response, dict) else None
                if isinstance(usage, dict):
                    self._record_usage(usage)
            elif event_type == "response.incomplete":
                # Generation was cut short (length/content filter), but the
                # stream itself reached its logical end.
                self._stream_finished = True
