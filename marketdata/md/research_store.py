"""Immutable content-addressed dossiers and independently versioned scenario results."""
import asyncio
import json
import logging
import math
import os
import statistics as st
import time
from datetime import datetime, timezone
from . import db, candles, config, http, research_engine as engine

log = logging.getLogger('research_store')


def settings():
    def val(key, default, low, high):
        try:
            result = float(os.environ.get(key, default))
            return max(low, min(high, result)) if math.isfinite(result) else default
        except ValueError: return default
    return {'retention_days': int(val('RESEARCH_RETENTION_DAYS', 35, 3, 180)),
            'fee_bps': val('RESEARCH_FEE_BPS', 5, 0, 100), 'slippage_bps': val('RESEARCH_SLIPPAGE_BPS', 5, 0, 1000)}


async def save(doc):
    if doc['id'] != engine.digest({k:v for k,v in doc.items() if k != 'id'}):
        raise ValueError('Dossier content hash mismatch')
    ts = datetime.fromisoformat(doc['generated_utc'])
    content = json.dumps(doc, allow_nan=False)
    # One full dossier / coin / hour. API output itself can refresh independently.
    async with db.pool.acquire() as c, c.transaction():
        inserted = await c.fetchval('''INSERT INTO research_dossiers(id,coin,ts,bucket,data,payload)
            VALUES($1,$2,$3,date_trunc('hour',$3::timestamptz),$4::jsonb,$5::text)
            ON CONFLICT DO NOTHING RETURNING id''', doc['id'], doc['coin'], ts, content, content)
        if inserted:
            for s in doc['scenarios']:
                scenario = {**s, 'regime': doc['layers']['regime'].get('regime'), **doc['cost_assumptions']}
                sid = engine.digest({'dossier_id': doc['id'], 'scenario': scenario})
                await c.execute('''INSERT INTO research_scenarios(id,dossier_id,coin,ts,data)
                    VALUES($1,$2,$3,$4,$5::jsonb) ON CONFLICT DO NOTHING''', sid, doc['id'], doc['coin'], ts, json.dumps(scenario))
        # Cascading scenario/results deletion keeps storage bounded.
        await c.execute("DELETE FROM research_dossiers WHERE coin=$1 AND ts<now()-$2::interval", doc['coin'],
                        __import__('datetime').timedelta(days=settings()['retention_days']))


async def history(coin, identity=None):
    async with db.pool.acquire() as c:
        if identity:
            row = await c.fetchrow('SELECT data,payload FROM research_dossiers WHERE coin=$1 AND id=$2', coin, identity)
            if not row: return None
            if row['payload'] is None:
                return {'id': identity, 'archive_integrity': 'legacy_jsonb_only', 'document': json.loads(row['data'])}
            doc = json.loads(row['payload'])
            if doc['id'] != engine.digest({k:v for k,v in doc.items() if k != 'id'}):
                raise ValueError('Archived dossier hash mismatch')
            return doc
        rows = await c.fetch('SELECT id,ts,data->>\'decision\' decision FROM research_dossiers WHERE coin=$1 AND payload IS NOT NULL ORDER BY ts DESC LIMIT 48', coin)
    return [{'id': r['id'], 'generated_utc': r['ts'].isoformat(), 'decision': r['decision']} for r in rows]


def apply_funding(result, scenario, observations):
    if result['status'] != 'evaluated' or not observations:
        return result
    try:
        rates = sorted((float(r['fundingTime'])/1000, float(r['fundingRate'])) for r in observations)
        start, end = result['triggered_epoch'], result['exit_epoch']
        # Both endpoints bracketed by actual settlement records: no assumed zero funding.
        if not rates or rates[0][0] > start or rates[-1][0] < end:
            return result
        import math
        if not all(math.isfinite(t) and math.isfinite(v) for t, v in rates): return result
        if any(b[0]-a[0] > 8*3600+60 for a,b in zip(rates,rates[1:]) if a[0] <= end and b[0] >= start):
            return result
        cost = sum(v for t,v in rates if start < t <= end)*100*scenario['direction']
        return {**result, 'funding_pct': cost, 'net_pct': result['net_before_funding_pct']-cost,
                'funding_method': 'Binance actual settlement rates times entry-notional approximation; bracketed coverage. Mark-notional changes not modeled.',
                'limitation': 'Modeled close entry and funding notional approximation, not executed PnL. OHLC ambiguity stop-first.'}
    except (TypeError, ValueError, KeyError):
        return result


async def evaluate_coin(coin):
    frame = await candles.load(coin, '15m', 400)  # Covers >72h; scenarios stop entering after 24h.
    bars = frame['rows']
    funding = None
    if frame['source'].startswith('binance'):
        async def load_funding():
            return await asyncio.wait_for(http.get('https://fapi.binance.com/fapi/v1/fundingRate',
                {'symbol': coin+'USDT', 'limit': 100}), 12)
        try:
            funding = await http.cached('research-funding:'+coin, 300, load_funding)
        except Exception:
            pass
    async with db.pool.acquire() as c:
        rows = await c.fetch('''SELECT s.id,s.data,ARRAY(SELECT horizon FROM research_outcomes o WHERE o.scenario_id=s.id AND o.terminal) finished FROM research_scenarios s
            WHERE s.coin=$1 AND s.ts>now()-interval '60 hours'
            AND (SELECT count(*) FROM research_outcomes o WHERE o.scenario_id=s.id AND o.terminal) < 4
            ORDER BY s.ts LIMIT 130''', coin)
    for row in rows:
        s = json.loads(row['data'])
        for h in engine.HORIZONS:
            if h in row["finished"]: continue
            result = engine.outcome(s, bars, h, s['fee_bps'], s['slippage_bps'])
            result = apply_funding(result, s, funding)
            terminal = result['status'] in ('expired', 'invalid_entry') or (result['status'] == 'evaluated' and (result.get('funding_pct') is not None or time.time() > result['exit_epoch']+9*3600))
            async with db.pool.acquire() as c:
                await c.execute('''INSERT INTO research_outcomes(scenario_id,horizon,ts,data,terminal)
                    VALUES($1,$2,now(),$3::jsonb,$4) ON CONFLICT(scenario_id,horizon)
                    DO UPDATE SET ts=EXCLUDED.ts,data=EXCLUDED.data,terminal=EXCLUDED.terminal
                    WHERE NOT research_outcomes.terminal''', row['id'], h, json.dumps(result), terminal)


async def performance(coin):
    async with db.pool.acquire() as c:
        rows = await c.fetch('''SELECT s.id,s.data scenario,o.data outcome FROM research_scenarios s
            JOIN research_outcomes o ON o.scenario_id=s.id WHERE s.coin=$1 ORDER BY s.ts LIMIT 16000''', coin)
    groups = {}
    latest = []
    for row in rows:
        s, o = json.loads(row['scenario']), json.loads(row['outcome'])
        latest.append({'scenario_id': row['id'], 'scenario': s, 'outcome': o})
        if o['status'] == 'evaluated': groups.setdefault(o['horizon_seconds'], []).append({**s, **o})
    summary = []
    for h in engine.HORIZONS:
        data = groups.get(h, [])
        # Non-overlapping cohort per horizon for descriptive validation.
        selected, until = [], 0
        for d in sorted(data, key=lambda x: x['created_epoch']):
            if d['created_epoch'] >= until:
                selected.append(d); until = max(d['created_epoch']+h, d['exit_epoch'])
        n = len(selected)
        by_regime = {}
        for d in selected:
            by_regime.setdefault(str(d.get('regime'))+':'+str(d['direction']), []).append(d)
        summary.append({'regime_direction': [{'group': k, 'samples': len(v), 'mean_net_before_funding_pct': st.fmean(x['net_before_funding_pct'] for x in v) if len(v) >= 20 else None} for k,v in by_regime.items()], 'horizon_seconds': h, 'raw_evaluated': len(data), 'nonoverlapping_samples': n,
                        'status': 'descriptive_only' if n >= 20 else 'insufficient_samples',
                        'mean_net_before_funding_pct': st.fmean(d['net_before_funding_pct'] for d in selected) if n >= 20 else None,
                        'positive_fraction': st.fmean(d['net_before_funding_pct'] > 0 for d in selected) if n >= 20 else None,
                        'walk_forward': engine.walk_forward(selected)})
    return {'coin': coin, 'horizons': summary, 'recent': latest[-24:], 'live_success_probability': None,
            'funding_status': 'per_outcome_coverage_gated', 'method': 'Prospectively archived scenarios; costs are assumptions, funding excluded. Same-bar ambiguity stop-first. No executed trades or profitability claim.'}


async def run():
    from . import research_service
    while True:
        for coin in config.COINS:
            try:
                doc = await research_service.generate(coin)
                await save(doc)
                await evaluate_coin(coin)
            except Exception:
                log.exception('Research lifecycle %s', coin)
        await asyncio.sleep(60)
