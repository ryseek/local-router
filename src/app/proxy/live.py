"""Ephemeral, metadata-only stream activity for the single-worker router.

No database writes, response bodies, subscriptions, or per-chunk allocations.
Recent completions are bounded and expire so short requests survive a UI poll.
"""
from collections import deque
from dataclasses import dataclass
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
    response_bytes: int = 0
    outcome: str | None = None
    finished_at: float | None = None


class LiveStreams:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.active: dict[str, LiveStream] = {}
        self.recent: deque[LiveStream] = deque(maxlen=20)

    def start(self, *, model: str, upstream: str, endpoint: str, t0: float) -> str:
        stream_id = str(uuid.uuid4())
        self.active[stream_id] = LiveStream(stream_id, model, upstream, endpoint, t0)
        return stream_id

    def update(self, stream_id: str, *, size: int, first_token_at: float | None, output_events: int) -> None:
        item = self.active.get(stream_id)
        if item is None:
            return
        item.response_bytes += size
        item.first_token_at = first_token_at
        if output_events > item.output_events:
            item.last_output_at = self.clock()
        item.output_events = output_events

    def finish(self, stream_id: str, outcome: str) -> None:
        item = self.active.pop(stream_id, None)
        if item is not None:
            item.outcome = outcome
            item.finished_at = self.clock()
            self.recent.appendleft(item)

    def snapshot(self) -> dict:
        now = self.clock()
        while self.recent and now - self.recent[-1].finished_at >= 15:
            self.recent.pop()
        active = list(self.active.values())
        streaming = sum(item.first_token_at is not None for item in active)
        return {
            "active_count": len(active),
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
            "events_per_second": (item.output_events - 1) / generation_seconds if item.output_events > 1 and generation_seconds > 0 else None,
            "response_bytes": item.response_bytes,
            "idle_ms": max(0, round((end - item.last_output_at) * 1000)) if item.last_output_at is not None else None,
        }
