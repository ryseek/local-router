"""Server-wide cache deltas must never substitute lifetime or per-request counts."""
import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import ServerCacheSample, Upstream
from app.stats import server_cache as cache


def exposition(q=1000, h=800, created=1, labels='engine="0",model_name="test"'):
    return (f'vllm:prefix_cache_queries_total{{{labels}}} {q}\n'
            f'vllm:prefix_cache_hits_total{{{labels}}} {h}\n'
            f'vllm:prefix_cache_queries_created{{{labels}}} {created}\n'
            f'vllm:prefix_cache_hits_created{{{labels}}} {created}\n')


def test_parse_labels_and_scientific_notation():
    before = cache.parse_counters(exposition('1e3', 800, labels='engine="0",model_name="a, \\"b\\""'))
    after = cache.parse_counters(exposition(1200, 950, labels='model_name="a, \\"b\\"",engine="0"'))
    assert cache.counter_delta(before, after) == (200, 150)
    assert cache.parse_counters('# comment\nother_metric 200\n') == {}


@pytest.mark.parametrize('body', [
    exposition(-1, 0), exposition(1, 2), exposition('NaN', 0), exposition('Inf', 0),
    exposition(1.5, 1), exposition(labels='invalid'), exposition() + exposition(),
    'vllm:prefix_cache_queries_total 100\n',
])
def test_bad_metrics_are_not_zero_hits(body):
    with pytest.raises(ValueError):
        cache.parse_counters(body)


def test_multi_engine_delta_and_resets():
    before = cache.parse_counters(exposition() + exposition(200, 100, labels='engine="1"'))
    after = cache.parse_counters(exposition(1100, 890) + exposition(220, 110, labels='engine="1"'))
    assert cache.counter_delta(before, after) == (120, 100)
    assert cache.counter_delta(before, before) == (0, 0)
    assert cache.counter_delta(before, cache.parse_counters(exposition())) is None
    assert cache.counter_delta({}, before) is None
    # Detect a restart even if the replacement counter already exceeds the old one.
    assert cache.counter_delta(cache.parse_counters(exposition()), cache.parse_counters(exposition(2000, 1800, created=2))) is None
    assert cache.counter_delta(cache.parse_counters(exposition()), cache.parse_counters(exposition(10, 8))) is None
    assert cache.counter_delta(cache.parse_counters(exposition()), cache.parse_counters(exposition(1010, 820))) is None
    assert cache.counter_delta(cache.parse_counters(exposition() + 'process_start_time_seconds 1'), cache.parse_counters(exposition() + 'process_start_time_seconds 2')) is None


async def test_window_deltas_coverage_and_restart_rebaseline(make_client, add_upstream):
    client, app = make_client()
    up = await add_upstream()
    base = datetime.now(timezone.utc) - timedelta(minutes=3)
    await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition()), base)
    first = (await client.get('/api/stats/server-cache?window=1h')).json()[0]
    assert first['queried_tokens'] is None  # never the initial lifetime 1000
    assert first['observed_seconds'] == 0
    await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition(1200, 950)), base + timedelta(seconds=30))
    # Replica/refresh duplication cannot double-count a sample.
    await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition(1200, 950)), base + timedelta(seconds=31))
    await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition(1500, 1000, created=2)), base + timedelta(seconds=60))
    await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition(1600, 1080, created=2)), base + timedelta(seconds=90))
    response = await client.get('/api/stats/server-cache?window=1h')
    assert response.headers['cache-control'] == 'no-store'
    row = response.json()[0]
    assert row['queried_tokens'] == 300
    assert row['hit_tokens'] == 230
    assert row['miss_tokens'] == 70
    assert row['hit_rate'] == pytest.approx(230 / 300)
    assert row['observed_seconds'] == 60
    assert row['unmeasured_samples'] == 2
    assert 'counters' not in row and 'source_key' not in row
    assert (await client.get('/api/stats/server-cache?window=bad')).status_code == 422


async def test_outage_long_gap_source_change_and_stale_status(make_client, add_upstream):
    client, app = make_client()
    up = await add_upstream()
    base = datetime.now(timezone.utc) - timedelta(minutes=10)
    await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition()), base)
    await cache.record_sample(app, up, 'unavailable', None, base + timedelta(seconds=30))
    await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition(1500, 1000)), base + timedelta(seconds=60))
    await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition(2000, 1500)), base + timedelta(seconds=200))
    row = (await client.get('/api/stats/server-cache?window=1h')).json()[0]
    assert row['queried_tokens'] is None
    assert row['status'] == 'stale'
    async with session_scope() as session:
        current = await session.get(Upstream, up.id)
        current.base_url = 'http://replacement'
    await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition(3000, 2500)), base + timedelta(seconds=230))
    row = (await client.get('/api/stats/server-cache')).json()[0]
    assert row['queried_tokens'] is None and row['status'] == 'collecting'


async def test_window_excludes_straddling_intervals_and_disabled_upstreams(make_client, add_upstream):
    client, app = make_client()
    up = await add_upstream()
    await add_upstream(name='disabled', enabled=False)
    base = datetime.now(timezone.utc) - timedelta(hours=1, seconds=15)
    for seconds, q in [(0, 1000), (30, 1100), (60, 1200)]:
        await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition(q, 800)), base + timedelta(seconds=seconds))
    short = (await client.get('/api/stats/server-cache?window=1h')).json()
    assert len(short) == 1
    assert short[0]['queried_tokens'] == 100  # first interval crosses the cutoff
    assert short[0]['hit_rate'] == 0
    assert (await client.get('/api/stats/server-cache?window=24h')).json()[0]['queried_tokens'] == 200


@pytest.mark.parametrize('mode,expected', [('ok', 'ok'), ('404', 'unsupported'), ('401', 'unavailable'), ('timeout', 'unavailable'), ('bad', 'invalid'), ('missing', 'unsupported'), ('big', 'invalid')])
async def test_scrape_auth_failures_and_size_limit(mode, expected, make_client, add_upstream):
    up = await add_upstream(api_key='test-secret')
    async def handler(request):
        assert request.url.path == '/metrics'
        assert request.headers['authorization'] == 'Bearer test-secret'
        if mode == 'timeout':
            raise httpx.ReadTimeout('test')
        body = {'bad': exposition('NaN', 0), 'missing': '# no counters', 'big': 'x' * (cache.MAX_BYTES + 1)}.get(mode, exposition())
        return httpx.Response(int(mode) if mode.isdigit() else 200, text=body)
    _, app = make_client(client_factory=lambda up: httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=up.base_url))
    status, counters = await cache.scrape(app, up)
    assert status == expected
    assert bool(counters) == (expected == 'ok')


async def test_collection_retention_and_api_empty_state(make_client, add_upstream):
    client, app = make_client(client_factory=lambda up: httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=exposition())), base_url=up.base_url))
    assert (await client.get('/api/stats/server-cache')).json() == []
    up = await add_upstream()
    await cache.record_sample(app, up, 'ok', cache.parse_counters(exposition()), datetime.now(timezone.utc) - timedelta(days=31))
    await cache.collect_once(app)
    async with session_scope() as session:
        samples = list(await session.scalars(select(ServerCacheSample)))
    assert len(samples) == 1
    row = (await client.get('/api/stats/server-cache')).json()[0]
    assert row['status'] == 'collecting' and row['queried_tokens'] is None


async def test_sampler_starts_and_stops_with_app(make_client, monkeypatch):
    called = asyncio.Event()
    async def collect(app):
        called.set()
    monkeypatch.setattr(cache, 'collect_once', collect)
    _, app = make_client()
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(called.wait(), 1)


async def test_prefill_median_resists_outliers_and_preserves_unknown(client, add_request_log):
    when = datetime.now(timezone.utc) - timedelta(minutes=5)
    for effective, uncached in [(100, 0), (200, 50), (10000, 10000), (None, None)]:
        await add_request_log(created_at=when, prefill_tps=effective, uncached_prefill_tps=uncached)
    summary = (await client.get('/api/stats/summary')).json()
    assert summary['prefill_tps_p50'] == 200
    assert summary['uncached_prefill_tps_p50'] == 50
    assert summary['prefill_tps_avg'] == pytest.approx(10300 / 3)
    points = (await client.get('/api/stats/series')).json()
    assert points[0]['prefill_tps_p50'] == 200
    assert points[0]['uncached_prefill_tps_p50'] == 50
    # The legacy mean remains available for API consumers.
    assert points[0]['prefill_tps_avg'] == summary['prefill_tps_avg']
