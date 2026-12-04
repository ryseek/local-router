"""Pydantic request/response models for the admin + stats APIs.

Shapes mirror the plan contract exactly:
- UpstreamOut exposes `has_api_key` — the key itself is never serialized.
- Base URLs are normalized (trailing `/` stripped) and must be http(s) here,
  so both create and patch paths validate in one place (422 on failure).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

REASONING_LEVELS = ("minimal", "low", "medium", "high", "xhigh", "max")
TokenPrice = Annotated[Decimal, Field(ge=0, le=9999999999, max_digits=18, decimal_places=8)]


def _normalize_base_url(value: str) -> str:
    stripped = value.rstrip("/")
    parts = urlsplit(stripped)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("base_url must be an absolute http(s) URL")
    return stripped


# ---------------------------------------------------------------- admin: upstreams


class UpstreamCreate(BaseModel):
    name: str
    base_url: str
    api_key: str | None = None
    enabled: bool = True
    native_token_stream: bool = False

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, v: str) -> str:
        return _normalize_base_url(v)


class UpstreamPatch(BaseModel):
    """Partial update; `api_key: null` clears the key (model_fields_set distinguishes
    'absent' from 'explicit null')."""

    name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    enabled: bool | None = None
    native_token_stream: bool | None = None

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, v: str | None) -> str | None:
        return None if v is None else _normalize_base_url(v)


class ModelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    model_id: str
    context_length: int | None
    max_output_tokens: int | None
    supports_tools: bool | None
    input_price_per_million: float | None
    cached_input_price_per_million: float | None
    output_price_per_million: float | None
    supports_vision: bool
    reasoning_levels: list[str]
    discovered_at: datetime | None


class ModelCatalogOut(ModelOut):
    upstream_id: uuid.UUID
    upstream_name: str


class ModelPatch(BaseModel):
    """Partial metadata update; null on a non-nullable column is rejected in the
    endpoint, `reasoning_levels` must be a subset here (422)."""

    context_length: int | None = Field(default=None, gt=0, le=2147483647, strict=True)
    max_output_tokens: int | None = Field(default=None, gt=0, le=2147483647, strict=True)
    supports_tools: bool | None = None
    input_price_per_million: TokenPrice | None = None
    cached_input_price_per_million: TokenPrice | None = None
    output_price_per_million: TokenPrice | None = None
    supports_vision: bool | None = None
    reasoning_levels: list[str] | None = None

    @field_validator("reasoning_levels")
    @classmethod
    def _check_levels(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and not set(v) <= set(REASONING_LEVELS):
            raise ValueError(
                f"reasoning_levels must be a subset of {','.join(REASONING_LEVELS)}"
            )
        return v


class UpstreamOut(BaseModel):
    id: uuid.UUID
    name: str
    base_url: str
    has_api_key: bool
    enabled: bool
    native_token_stream: bool
    created_at: datetime
    models: list[ModelOut] = []


class HealthResult(BaseModel):
    ok: bool
    latency_ms: int | None = None
    error: str | None = None


class DiscoverResult(BaseModel):
    ok: bool
    added: list[str] = []
    updated: list[str] = []
    removed: list[str] = []
    error: str | None = None


# ---------------------------------------------------------------- request logs


class RequestLogOut(BaseModel):
    """Every request_logs column, ORM order. UUIDs/datetimes serialize to JSON
    strings by pydantic."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    endpoint: str
    requested_model: str
    upstream_id: uuid.UUID | None
    upstream_name: str | None
    stream: bool
    outcome: str
    status_code: int | None
    error: str | None
    prompt_tokens: int | None
    cached_prompt_tokens: int | None
    uncached_prompt_tokens: int | None
    uncached_prefill_tps: float | None
    completion_tokens: int | None
    reasoning_tokens: int | None
    token_source: str
    ttft_ms: int | None
    duration_ms: int
    prefill_tps: float | None
    decode_tps: float | None
    modality: str
    reasoning_effort: str | None
    client: str | None


class RequestLogPage(BaseModel):
    items: list[RequestLogOut]
    next_cursor: str | None


# ---------------------------------------------------------------- stats


class SavingsStats(BaseModel):
    currency: str = "USD"
    configured_models: int
    requests: int
    priced_requests: int
    unpriced_requests: int
    unknown_cache_requests: int
    missing_token_requests: int
    estimated_token_requests: int
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    input_cost: float
    cached_input_cost: float
    output_cost: float
    total_cost: float


class StatsSummary(BaseModel):
    requests: int
    ok: int
    errors: int
    cancelled: int
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int
    prefill_tps_p50: float | None
    uncached_prefill_tps_p50: float | None
    prefill_tps_avg: float | None
    uncached_prefill_tps_avg: float | None
    cached_prompt_tokens: int
    uncached_prompt_tokens: int
    cache_hits: int
    cache_misses: int
    cache_unknown: int
    decode_tps_avg: float | None
    ttft_p50_ms: float | None
    ttft_p95_ms: float | None
    duration_p95_ms: float | None


class SeriesPoint(BaseModel):
    bucket: datetime
    series_name: str
    requests: int
    prompt_tokens: int
    completion_tokens: int
    prefill_tps_p50: float | None
    uncached_prefill_tps_p50: float | None
    prefill_tps_avg: float | None
    uncached_prefill_tps_avg: float | None
    cached_prompt_tokens: int
    uncached_prompt_tokens: int
    cache_hits: int
    cache_misses: int
    cache_unknown: int
    decode_tps_avg: float | None
    ttft_p95_ms: float | None


class ServerCacheStats(BaseModel):
    upstream_id: uuid.UUID
    upstream_name: str
    status: str
    last_sample_at: datetime | None
    queried_tokens: int | None
    hit_tokens: int | None
    miss_tokens: int | None
    hit_rate: float | None
    observed_seconds: float
    observed_from: datetime | None
    observed_to: datetime | None
    unmeasured_samples: int
    window_seconds: float


# ---------------------------------------------------------------- usage dashboard


class UsageOverview(BaseModel):
    """Lifetime totals for the requests-section usage header and stat strip."""

    requests: int
    ok: int
    errors: int
    cancelled: int
    sessions: int
    prompt_tokens: int
    completion_tokens: int
    cached_prompt_tokens: int
    cache_hits: int
    cache_misses: int
    cache_unknown: int
    decode_tps_weighted: float | None
    ttft_p95_ms: float | None
    duration_p95_ms: float | None


class UsageDay(BaseModel):
    """One heatmap cell: a UTC calendar day with traffic inside the past year."""

    day: date
    requests: int
    prompt_tokens: int
    completion_tokens: int
    tokens: int
    errors: int


class UsageModelStat(BaseModel):
    """Per-model lifetime row of the 'By model' table."""

    model: str
    requests: int
    prompt_tokens: int
    completion_tokens: int
    cached_prompt_tokens: int
    cache_hits: int
    cache_misses: int
    prefill_tps_p50: float | None
    decode_tps_weighted: float | None
    errors: int


class UsageUpstreamStat(BaseModel):
    """Per-upstream lifetime row of the 'By controller' table."""

    upstream: str
    requests: int
    prompt_tokens: int
    completion_tokens: int
    decode_tps_weighted: float | None
    duration_p95_ms: float | None
    errors: int


class UsageErrorRow(BaseModel):
    """Failed-outcome counts grouped by outcome and model."""

    outcome: str
    model: str
    requests: int
    last_at: datetime
