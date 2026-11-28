import copy
import json
import math
from datetime import datetime, timedelta, timezone
import pytest
from md import research_engine as e, research_providers as p, option_metrics


def bars(n=200, step=900):
    return [{'ts': i*step, 'close_ts': (i+1)*step, 'open': 100+i*.1, 'high': 101+i*.1,
             'low': 99+i*.1, 'close': 100+i*.1, 'volume': 10} for i in range(n)]


def test_regime_gaps_and_causal_prefix():
    b = bars(); assert e.regime(b)['regime'] == 'trend_up'
    prefix = copy.deepcopy(b[:100]); expected = e.regime(prefix)
    b[-1]['close'] = 9999
    assert e.regime(b[:100]) == expected
    assert e.regime(b[:20])['status'] == 'insufficient_history'
    assert e.regime(b[:80]+b[81:])['status'] == 'insufficient_history'


def test_structure_zero_volume_and_future_confirmation():
    b = bars(); result = e.structure(b)
    assert result['status'] == 'available'
    for r in b: r['volume'] = 0
    assert all(v['value'] is None for v in e.structure(b)['avwap'])
    # Swing at index 80 cannot be a confirmed pivot before index 82.
    b = bars(); b[80]['high'] = 150
    assert all(x['pivot_ts'] != b[80]['ts'] for x in e.structure(b[:82])['events'])
    b[85]['close'] = 151; b[85]['high'] = 152
    assert any(x['pivot_ts'] == b[80]['ts'] and x['confirmed_ts'] >= b[82]['close_ts'] for x in e.structure(b[:86])['events'])


def test_fvg_fills_only_after_formation():
    b = bars(70)
    b[65].update(high=130, low=125, open=127, close=128)
    b[66].update(high=131, low=126, open=128, close=129)
    b[67].update(high=126, low=104, open=120, close=110)
    g = [x for x in e.structure(b)['fvg'] if x['formed_ts'] == b[65]['close_ts'] and x['direction'] == 1][0]
    assert g['status'] == 'filled'; assert g['last_touch_ts'] > g['formed_ts']


def test_relative_alignment_and_flat_correlation():
    b = bars(170, 3600)
    result = e.relative_strength({'BTC': {'rows': b}, 'SOL': {'rows': b}}, {'SOL': 'L1'})
    assert result['comparisons'][0]['relative_return_24h_pct'] == 0
    assert result['sectors'][0]['monitored_members'] == 1
    assert e.relative_strength({'BTC': {'rows': b}, 'SOL': {'rows': b[::2]}})['comparisons'][0]['status'] == 'insufficient_history'


def scenario():
    return {'created_epoch': 0, 'expires_epoch': 86400, 'direction': 1, 'trigger': 100, 'invalidation': 95, 'target': 110}


def test_outcomes_no_future_and_conservative_ambiguity():
    b = bars(5)
    b[0].update(close=99); b[1].update(close=101)
    b[2].update(low=94, high=111)
    r = e.outcome(scenario(), b, 900)
    assert r['exit_reason'] == 'ambiguous_stop_first'
    assert r['gross_pct'] < 0 and r['net_before_funding_pct'] < r['gross_pct']
    assert r['net_pct'] is None
    assert e.outcome(scenario(), b, 900, asof=900)['status'] == 'pending'
    assert e.outcome(scenario(), b[:2], 900)['status'] != 'evaluated'


def test_short_gap_stop_and_expiry():
    s = {**scenario(), 'direction': -1, 'invalidation': 105, 'target': 90}
    b = bars(5); b[0]['close'] = 101; b[1]['close'] = 99; b[2].update(open=110, high=112, low=108, close=110)
    r = e.outcome(s, b, 900)
    assert r['exit'] == 110 and r['gross_pct'] < 0
    assert e.outcome({**scenario(), 'expires_epoch': 1}, bars(100), 900)['status'] == 'expired'


def test_liquidity_reset_and_warming():
    old = {}; book = {'sources': [{'venue': 'x', 'market': 'spot', 'status': 'live', 'bands_bps': {'10': {'fully_covered': True, 'bid_usd': 100, 'ask_usd': 100}}}]}
    assert e.liquidity_change(old, book, 10)['status'] == 'warming_up'
    assert e.liquidity_change(old, book, 70)['status'] == 'available'
    assert e.liquidity_change(old, book, 1000)['status'] == 'warming_up'
    e.liquidity_change(old, {'sources': []}, 1001); assert not old


def test_events_entities_validation():
    assert p.events(None, 0)['status'] == 'not_configured'
    assert p.events('[{"at_utc":"2026-01-01"}]', 0)['status'] == 'invalid_configuration'
    row = {'coin': 'BTC', 'observed_utc': '1970-01-01T00:00:00+00:00', 'provider': 'fixture', 'source_url': 'https://example.org', 'label_method': 'provider labels', 'net_exchange_inflow_usd': 10}
    assert p.entity_observations(json.dumps([row]), 'BTC', 100)['status'] == 'available'
    assert p.entity_observations(json.dumps([row]), 'BTC', 5000)['status'] == 'unavailable'
    row['net_exchange_inflow_usd'] = True
    assert p.entity_observations(json.dumps([row]), 'BTC', 10)['status'] == 'invalid_configuration'


def test_surface_insufficient_delta_does_not_invent_skew():
    now = datetime.now(timezone.utc)
    row = {'strike': 100, 'forward': 100, 'iv': .5, 'oi': 10, 'side': 'C', 'rate': 0}
    result = option_metrics.volatility_surface({now+timedelta(days=30): [row]}, now)
    assert result['maturities'][0]['put_minus_call_skew_vol_points'] is None
    assert result['maturities'][0]['status'] == 'partial'


def test_walkforward_never_uses_unresolved_labels():
    rows = [{'created_epoch': i, 'exit_epoch': 10000, 'net_before_funding_pct': 1, 'regime': 'range', 'direction': 1} for i in range(100)]
    assert e.walk_forward(rows)['samples'] == 0
    for i, r in enumerate(rows): r['exit_epoch'] = i+.5
    assert e.walk_forward(rows)['samples'] == 80
    assert e.walk_forward(rows)['live_success_probability'] is None


def test_content_hash_and_critic():
    assert e.digest({'a': 1, 'b': 2}) == e.digest({'b': 2, 'a': 1})
    d = {'layers': {'structure': {'status': 'available'}}, 'blockers': ['missing feeds'], 'counter_evidence': []}
    assert e.critic(d)['abstain']


@pytest.mark.asyncio
async def test_llm_disabled_without_credentials(monkeypatch):
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    assert (await p.synthesize({}))['status'] == 'not_configured'


def test_funding_requires_bracketing_and_handles_short_receipt():
    from md.research_store import apply_funding
    r = {'status': 'evaluated', 'triggered_epoch': 100, 'exit_epoch': 300, 'net_before_funding_pct': 1}
    rates = [{'fundingTime': 0, 'fundingRate': '.001'}, {'fundingTime': 200000, 'fundingRate': '.002'}, {'fundingTime': 400000, 'fundingRate': '.001'}]
    assert apply_funding(r, {'direction': 1}, rates)['net_pct'] == .8
    assert apply_funding(r, {'direction': -1}, rates)['net_pct'] == 1.2
    assert 'net_pct' not in apply_funding(r, {'direction': 1}, rates[:-1])


@pytest.mark.asyncio
async def test_store_immutable_idempotent_and_writer_guard(monkeypatch):
    import os
    import asyncpg
    from uuid import uuid4
    from md import db,config,research_store
    url = os.environ.get('TEST_DATABASE_URL')
    if not url: pytest.skip('TEST_DATABASE_URL required')
    schema = 'research_test_'+uuid4().hex
    admin = await asyncpg.connect(url)
    await admin.execute(f'CREATE SCHEMA {schema}')
    monkeypatch.setattr(config,'DATABASE_URL',url+('&' if '?' in url else '?')+'search_path='+schema)
    try:
        await db.init()
        now = datetime.now(timezone.utc)
        doc = {'id': 'fixture-hash', 'coin': 'BTC', 'generated_utc': now.isoformat(), 'decision': 'BEKLE',
               'layers': {'regime': {'regime': 'range'}}, 'scenarios': [scenario()],
               'cost_assumptions': {'fee_bps': 5, 'slippage_bps': 5}, 'numeric_edge_cases': [-0.0, 1e20, 1e-20]}
        doc['id'] = e.digest({k:v for k,v in doc.items() if k != 'id'})
        await research_store.save(doc); await research_store.save(doc)
        assert len(await research_store.history('BTC')) == 1
        assert (await research_store.history('BTC',doc['id'])) == doc
        async with db.pool.acquire() as c:
            assert await c.fetchval('SELECT count(*) FROM research_scenarios') == 1
            with pytest.raises(asyncpg.RaiseError):
                await c.execute("UPDATE research_dossiers SET data='{}'")
            await c.execute("DELETE FROM research_dossiers")
            assert await c.fetchval('SELECT count(*) FROM research_scenarios') == 0
    finally:
        if db.pool: await db.pool.close()
        await admin.execute(f'DROP SCHEMA {schema} CASCADE'); await admin.close()
