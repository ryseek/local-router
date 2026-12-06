"""Historical derived rates are repaired without removing request telemetry."""
import runpy
from pathlib import Path

import pytest
from sqlalchemy import text

from app.db import session_scope


async def test_historical_decode_repair(monkeypatch, add_request_log, client):
    probe = await add_request_log(stream=True, ttft_ms=970, duration_ms=971,
                                  completion_tokens=1, prompt_tokens=3816, decode_tps=1000)
    normal = await add_request_log(stream=True, ttft_ms=250, duration_ms=6250,
                                   completion_tokens=61, decode_tps=61 / 6)
    module = runpy.run_path(str(Path(__file__).parents[1] / "alembic/versions/0006_decode_interval.py"))
    statements = []
    monkeypatch.setattr(module["op"], "execute", statements.append)
    module["upgrade"]()
    async with session_scope() as session:
        for sql in statements:
            await session.execute(text(sql))
    repaired = (await client.get(f"/api/requests/{probe.id}")).json()
    assert repaired["decode_tps"] is None
    assert repaired["prompt_tokens"] == 3816
    assert repaired["completion_tokens"] == 1
    assert (await client.get(f"/api/requests/{normal.id}")).json()["decode_tps"] == 10
    stats = (await client.get("/api/stats/summary?window=1h")).json()
    assert stats["requests"] == 2
    assert stats["decode_tps_avg"] == pytest.approx(10)


async def test_decode_cap_restore(monkeypatch, add_request_log, client):
    # Rows nulled by the old 500 tok/s cap regain their rate when the implied
    # rate fits the raised cap; single-flush bursts and non-streams stay NULL.
    fast = await add_request_log(stream=True, ttft_ms=122, duration_ms=271,
                                 completion_tokens=86)
    burst = await add_request_log(stream=True, ttft_ms=1007, duration_ms=1009,
                                  completion_tokens=34)
    normal = await add_request_log(stream=True, ttft_ms=250, duration_ms=6250,
                                   completion_tokens=61, decode_tps=10.0)
    quiet = await add_request_log(stream=False, completion_tokens=86)
    module = runpy.run_path(str(Path(__file__).parents[1] / "alembic/versions/0010_decode_cap_restore.py"))
    statements = []
    monkeypatch.setattr(module["op"], "execute", statements.append)
    module["upgrade"]()
    async with session_scope() as session:
        for sql in statements:
            await session.execute(text(sql))
    assert (await client.get(f"/api/requests/{fast.id}")).json()["decode_tps"] == pytest.approx(85 / 0.149)
    assert (await client.get(f"/api/requests/{burst.id}")).json()["decode_tps"] is None
    assert (await client.get(f"/api/requests/{normal.id}")).json()["decode_tps"] == 10.0
    assert (await client.get(f"/api/requests/{quiet.id}")).json()["decode_tps"] is None
    statements.clear()
    module["downgrade"]()
    async with session_scope() as session:
        for sql in statements:
            await session.execute(text(sql))
    assert (await client.get(f"/api/requests/{fast.id}")).json()["decode_tps"] is None
    assert (await client.get(f"/api/requests/{normal.id}")).json()["decode_tps"] == 10.0


async def test_burst_decode_nulled(monkeypatch, add_request_log, client):
    burst = await add_request_log(stream=True, ttft_ms=1007, duration_ms=1009,
                                  completion_tokens=34, prompt_tokens=32632,
                                  decode_tps=16500.0)
    normal = await add_request_log(stream=True, ttft_ms=250, duration_ms=6250,
                                   completion_tokens=61, decode_tps=10.0)
    module = runpy.run_path(str(Path(__file__).parents[1] / "alembic/versions/0008_decode_plausibility.py"))
    statements = []
    monkeypatch.setattr(module["op"], "execute", statements.append)
    module["upgrade"]()
    async with session_scope() as session:
        for sql in statements:
            await session.execute(text(sql))
    assert (await client.get(f"/api/requests/{burst.id}")).json()["decode_tps"] is None
    assert (await client.get(f"/api/requests/{normal.id}")).json()["decode_tps"] == 10.0
