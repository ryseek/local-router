"""Ephemeral, metadata-only stream activity for the single-worker router.

No database writes, response bodies, subscriptions, or per-chunk history.
Recent completions are bounded and expire so short requests survive a UI poll.
"""
from collections import deque
from dataclasses import dataclass
import math
import time
import uuid
from typing import Callable


@dataclass
class LiveStream:
    id: str
    model: str
    upstream: str
    endpoint: str
    started_at: float
    first_token_at: float | None = None
    last_output_at: float | None = None
    output_events: int = 0
    output_tokens: int | None = None
    has_live_usage: bool = False
    response_bytes: int = 0
    outcome: str | None = None
    finished_at: float | None = None


class LiveStreams:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.active: dict[str, LiveStream] = {}
        self.recent: deque[LiveStream] = deque(maxlen=20)
        # Completed one-second buckets are independent of dashboard polling.
        # Keep only the current bucket and its two predecessors.
        self._first_full_second = math.ceil(self.clock())
        self._token_seconds: dict[int, int] = {}
        self._unmeasured_seconds: set[int] = set()

    def _prune_seconds(self, now: float) -> None:
        oldest = math.floor(now) - 2
        for second in list(self._token_seconds):
            if second < oldest:
                del self._token_seconds[second]
        self._unmeasured_seconds.intersection_update(range(oldest, oldest + 3))

    def _mark_unmeasured(self, item: LiveStream, now: float) -> None:
        if item.first_token_at is not None and not item.has_live_usage:
            end = math.floor(now)
            start = max(math.floor(item.first_token_at), end - 2)
            self._unmeasured_seconds.update(range(start, end + 1))

    def start(self, *, model: str, upstream: str, endpoint: str, t0: float) -> str:
        stream_id = str(uuid.uuid4())
        self.active[stream_id] = LiveStream(stream_id, model, upstream, endpoint, t0)
        return stream_id

    def update(self, stream_id: str, *, size: int, first_token_at: float | None, output_events: int,
               output_tokens: int | None = None, has_live_usage: bool = False) -> None:
        item = self.active.get(stream_id)
        if item is None:
            return
        now = self.clock()
        self._prune_seconds(now)
        item.response_bytes += size
        item.first_token_at = first_token_at
        if output_events > item.output_events:
            item.last_output_at = now
        item.output_events = output_events
        if output_tokens is not None:
            second = math.floor(now)
            if item.has_live_usage and item.output_tokens is not None:
                delta = output_tokens - item.output_tokens
                if delta >= 0:
                    self._token_seconds[second] = self._token_seconds.get(second, 0) + delta
                else:
                    # A corrected counter is not negative generation speed.
                    self._unmeasured_seconds.add(second)
            elif has_live_usage and output_tokens > 0:
                # First report establishes a baseline. Its historical tokens
                # cannot all be attributed to this particular second.
                self._unmeasured_seconds.add(second)
            item.output_tokens = output_tokens
        self._mark_unmeasured(item, now)
        item.has_live_usage = item.has_live_usage or has_live_usage

    def finish(self, stream_id: str, outcome: str) -> None:
        item = self.active.pop(stream_id, None)
        if item is not None:
            item.outcome = outcome
            item.finished_at = self.clock()
            self._prune_seconds(item.finished_at)
            self._mark_unmeasured(item, item.finished_at)
            self.recent.appendleft(item)

    def snapshot(self) -> dict:
        now = self.clock()
        while self.recent and now - self.recent[-1].finished_at >= 15:
            self.recent.pop()
        active = list(self.active.values())
        self._prune_seconds(now)
        for item in active:
            self._mark_unmeasured(item, now)
        last_second = math.floor(now) - 1
        speed_status = "warming" if last_second < self._first_full_second else (
            "unavailable" if last_second in self._unmeasured_seconds else "ready"
        )
        streaming = sum(item.first_token_at is not None for item in active)
        return {
            "active_count": len(active),
            "total_tokens_per_second": self._token_seconds.get(last_second, 0) if speed_status == "ready" else None,
            "token_speed_status": speed_status,
            "waiting_count": len(active) - streaming,
            "streaming_count": streaming,
            "items": [self._serialize(item, now) for item in active[:50]],
            "recent": [self._serialize(item, now) for item in self.recent],
        }

    @staticmethod
    def _serialize(item: LiveStream, now: float) -> dict:
        end = item.finished_at if item.finished_at is not None else now
        generation_seconds = end - item.first_token_at if item.first_token_at is not None else 0
        return {
            "id": item.id,
            "model": item.model,
            "upstream": item.upstream,
            "endpoint": item.endpoint,
            "phase": item.outcome or ("streaming" if item.first_token_at is not None else "waiting"),
            "elapsed_ms": max(0, round((end - item.started_at) * 1000)),
            "ttft_ms": max(0, round((item.first_token_at - item.started_at) * 1000)) if item.first_token_at is not None else None,
            "output_events": item.output_events,
            "output_tokens": item.output_tokens,
            "tokens_per_second": (item.output_tokens - 1) / generation_seconds
            if item.output_tokens is not None and item.output_tokens > 1 and generation_seconds > 0 else None,
            "events_per_second": (item.output_events - 1) / generation_seconds if item.output_events > 1 and generation_seconds > 0 else None,
            "response_bytes": item.response_bytes,
            "idle_ms": max(0, round((end - item.last_output_at) * 1000)) if item.last_output_at is not None else None,
        }
