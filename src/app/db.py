"""Async engine/session plumbing.

Engines are cached per database URL so tests (router_test) and an app
created with custom settings coexist cleanly.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from .config import get_settings

_caches: dict[str, tuple[AsyncEngine, async_sessionmaker[AsyncSession]]] = {}


def _pair(database_url: str | None = None) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    url = database_url or get_settings().database_url
    pair = _caches.get(url)
    if pair is None:
        engine = create_async_engine(url, pool_pre_ping=True)
        pair = (engine, async_sessionmaker(engine, expire_on_commit=False))
        _caches[url] = pair
    return pair


def get_engine(database_url: str | None = None) -> AsyncEngine:
    return _pair(database_url)[0]


def get_sessionmaker(database_url: str | None = None) -> async_sessionmaker[AsyncSession]:
    return _pair(database_url)[1]


async def dispose_all() -> None:
    for engine, _ in _caches.values():
        await engine.dispose()
    _caches.clear()


class session_scope:
    """`async with session_scope() as s:` — commit on clean exit, rollback on raise."""

    def __init__(self, **kw: Any) -> None:
        self._sm = get_sessionmaker(kw.pop("database_url", None))
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> AsyncSession:
        self._session = self._sm()
        return self._session

    async def __aexit__(self, exc_type, exc, tb) -> bool | None:
        assert self._session is not None
        try:
            if exc_type is not None:
                await self._session.rollback()
            else:
                await self._session.commit()
        finally:
            await self._session.close()
        return None


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency for admin/stats routers."""
    async with session_scope() as session:
        yield session
