"""ORM schema — the single schema contract shared by migration, admin, stats, UI."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Upstream(Base):
    __tablename__ = "upstreams"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(Text, unique=True)
    base_url: Mapped[str] = mapped_column(Text)
    api_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    native_token_stream: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
        server_onupdate=text("now()"),
    )


class Model(Base):
    __tablename__ = "models"
    __table_args__ = (
        UniqueConstraint("upstream_id", "model_id", name="uq_models_upstream_model"),
        Index("ix_models_model_id", "model_id"),
        *(
            CheckConstraint(f"{field} >= 0 AND {field} <= 9999999999", name=f"ck_models_{field}")
            for field in (
                "input_price_per_million", "cached_input_price_per_million", "output_price_per_million"
            )
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    upstream_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("upstreams.id", ondelete="CASCADE"), nullable=False
    )
    model_id: Mapped[str] = mapped_column(Text, nullable=False)
    context_length: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    supports_tools: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    input_price_per_million: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    cached_input_price_per_million: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    output_price_per_million: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    supports_vision: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    reasoning_levels: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    discovered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RequestLog(Base):
    __tablename__ = "request_logs"
    __table_args__ = (
        CheckConstraint("endpoint IN ('chat','responses')", name="ck_request_logs_endpoint"),
        CheckConstraint(
            "outcome IN ('ok','cancelled','upstream_error','client_error','router_error')",
            name="ck_request_logs_outcome",
        ),
        CheckConstraint(
            "token_source IN ('upstream','estimated','mixed','none')",
            name="ck_request_logs_token_source",
        ),
        CheckConstraint("modality IN ('text','image')", name="ck_request_logs_modality"),
        Index("ix_request_logs_created_at", "created_at"),
        Index("ix_request_logs_created_at_id", "created_at", "id"),
        Index("ix_request_logs_requested_model", "requested_model"),
        Index("ix_request_logs_upstream_id", "upstream_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    requested_model: Mapped[str] = mapped_column(Text, nullable=False)
    upstream_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("upstreams.id", ondelete="SET NULL"), nullable=True
    )
    upstream_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    stream: Mapped[bool] = mapped_column(Boolean, nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cached_prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uncached_prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uncached_prefill_tps: Mapped[float | None] = mapped_column(Float, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_source: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'none'")
    )
    ttft_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    prefill_tps: Mapped[float | None] = mapped_column(Float, nullable=True)
    decode_tps: Mapped[float | None] = mapped_column(Float, nullable=True)
    modality: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'text'"))
    reasoning_effort: Mapped[str | None] = mapped_column(Text, nullable=True)
    client: Mapped[str | None] = mapped_column(Text, nullable=True)


class ServerCacheSample(Base):
    __tablename__ = "server_cache_samples"
    __table_args__ = (Index("ix_server_cache_samples_upstream_time", "upstream_id", "created_at"),
                      Index("ix_server_cache_samples_created_at", "created_at"))

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    upstream_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("upstreams.id", ondelete="CASCADE"))
    source_key: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text)
    counters: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    interval_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observed_seconds: Mapped[float] = mapped_column(Float, default=0)
    query_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    hit_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
