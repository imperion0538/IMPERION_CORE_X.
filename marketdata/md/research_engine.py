"""Causal research calculations. Never executes orders."""
import hashlib
import json
import math
import statistics as st

VERSION = '3.0.1'
HORIZONS = (900, 3600, 14400, 86400)


def digest(doc):
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(',', ':'), allow_nan=False, default=str).encode()).hexdigest()


def contiguous(rows, period=900, minimum=60):
    return len(rows) >= minimum and all(b['ts']-a['ts'] == period for a, b in zip(rows, rows[1:]))


def regime(rows, period=900):
    if not contiguous(rows, period):
        return {'status': 'insufficient_history', 'regime': None}
    c = [r['close'] for r in rows]
    ret = [math.log(b/a) for a, b in zip(c, c[1:])]
    base = st.pstdev(ret[-60:-12])
    ratio = st.pstdev(ret[-12:])/base if base > 1e-12 else None
    travel = sum(abs(b-a) for a, b in zip(c[-21:], c[-20:]))
    efficiency = abs(c[-1]-c[-21])/travel if travel else 0
    fast, slow = st.fmean(c[-20:]), st.fmean(c[-50:])
    old = st.fmean(c[-25:-5])-st.fmean(c[-55:-5])
    label = ('stress' if ratio and ratio >= 2.5 and abs(c[-1]/c[-5]-1) >= .02 else
             'transition' if (fast-slow)*old < 0 else 'volatility_expansion' if ratio and ratio >= 1.5 else
             'trend_up' if efficiency >= .35 and fast > slow else 'trend_down' if efficiency >= .35 and fast < slow else 'range')
    return {'status': 'available', 'regime': label, 'volatility_ratio': ratio, 'efficiency_20': efficiency,
            'last_close_ts': rows[-1]['close_ts'], 'method': 'Closed bars: 12/48 volatility, 20-bar efficiency, 20/50 SMA cross. Heuristic, not a probability.'}


def structure(rows, period=900):
    if not contiguous(rows, period):
        return {'status': 'insufficient_history'}
    high = low = None
    direction = 0
    events, gaps = [], []
    for i, b in enumerate(rows):
        if i >= 4:
            j = i-2
            w = rows[j-2:j+3]
            for side in ('high', 'low'):
                value = rows[j][side]
                yes = all(value > x[side] if side == 'high' else value < x[side] for k, x in enumerate(w) if k != 2)
                if yes:
                    swing = {'level': value, 'pivot_ts': rows[j]['ts'], 'broken': False}
                    if side == 'high': high = swing
                    else: low = swing
        for side, swing in ((1, high), (-1, low)):
            if swing and not swing['broken'] and (b['close']-swing['level'])*side > 0:
                events.append({'kind': 'CHoCH' if direction and direction != side else 'BOS', 'direction': side,
                               'level': swing['level'], 'confirmed_ts': b['close_ts'], 'pivot_ts': swing['pivot_ts']})
                swing['broken'] = True
                direction = side
        for g in gaps:
            if g['status'] == 'filled': continue
            touch = b['low'] <= g['upper'] if g['direction'] == 1 else b['high'] >= g['lower']
            filled = b['low'] <= g['lower'] if g['direction'] == 1 else b['high'] >= g['upper']
            if touch:
                g.update(status='filled' if filled else 'touched', last_touch_ts=b['close_ts'])
        if i >= 2:
            a = rows[i-2]
            if b['low'] > a['high'] or b['high'] < a['low']:
                up = b['low'] > a['high']
                gaps.append({'direction': 1 if up else -1, 'lower': a['high'] if up else b['high'],
                             'upper': b['low'] if up else a['low'], 'formed_ts': b['close_ts'], 'status': 'open'})
    day = int(rows[-1]['ts']//86400)*86400
    anchors = [('utc_day', day)]
    if events: anchors.append(('confirmed_structure', events[-1]['confirmed_ts']-period))
    vwaps = []
    for name, ts in anchors:
        bars = [b for b in rows if b['ts'] >= ts]
        vol = sum(b['volume'] for b in bars)
        complete = bool(bars) and bars[0]['ts'] == ts
        vwaps.append({'anchor': name, 'anchor_ts': ts, 'value': sum((b['high']+b['low']+b['close'])/3*b['volume'] for b in bars)/vol if vol and complete else None,
                      'status': 'available' if vol and complete else 'insufficient_history'})
    prev = [b for b in rows if day-86400 <= b['ts'] < day]
    complete = len(prev) == 86400//period
    return {'status': 'available', 'events': events[-12:], 'fvg': gaps[-30:], 'avwap': vwaps,
            'previous_session': {'high': max(b['high'] for b in prev) if complete else None,
                                 'low': min(b['low'] for b in prev) if complete else None, 'complete': complete},
            'method': '2-left/2-right confirmed pivots, close breaks, three-candle FVG lifecycle. AVWAP is typical-price/base-volume candle approximation, not tick VWAP.'}


def relative_strength(frames, sectors=None):
    sectors = sectors or {}
    out = []
    for coin, frame in frames.items():
        for benchmark in ('BTC', 'ETH'):
            if benchmark == coin or benchmark not in frames: continue
            own = {r['ts']: r['close'] for r in frame['rows']}
            ref = {r['ts']: r['close'] for r in frames[benchmark]['rows']}
            ts = sorted(set(own) & set(ref))[-169:]
            if len(ts) < 25 or any(b-a != 3600 for a, b in zip(ts, ts[1:])):
                out.append({'coin': coin, 'benchmark': benchmark, 'status': 'insufficient_history'})
                continue
            x = [math.log(own[b]/own[a]) for a, b in zip(ts, ts[1:])]
            y = [math.log(ref[b]/ref[a]) for a, b in zip(ts, ts[1:])]
            sx, sy = st.pstdev(x), st.pstdev(y)
            mx, my = st.fmean(x), st.fmean(y)
            cov = st.fmean((a-mx)*(b-my) for a, b in zip(x, y))
            out.append({'coin': coin, 'benchmark': benchmark, 'status': 'available', 'samples': len(x), 'end_ts': ts[-1],
                        'correlation': max(-1, min(1, cov/sx/sy)) if sx > 1e-12 and sy > 1e-12 else None,
                        'relative_return_24h_pct': ((own[ts[-1]]/own[ts[-25]])/(ref[ts[-1]]/ref[ts[-25]])-1)*100,
                        'sector': sectors.get(coin, 'unclassified')})
    groups = {}
    for r in out:
        if r['status'] == 'available' and r['benchmark'] == 'BTC' and r['sector'] != 'unclassified':
            groups.setdefault(r['sector'], []).append(r['relative_return_24h_pct'])
    return {'status': 'available' if any(r['status'] == 'available' for r in out) else 'insufficient_history', 'comparisons': out,
            'sectors': [{'sector': k, 'monitored_members': len(v), 'median_relative_return_24h_pct': st.median(v)} for k, v in groups.items()],
            'method': 'Timestamp-aligned closed hourly bars; configured monitored universe only.'}


def positioning(report):
    d = report.get('derivatives') or {}
    oi = (d.get('oi_change_pct') or {}).get('4h')
    price = report.get('timeframes', {}).get('1h', {}).get('change_4bars_pct')
    markets = (report.get('price_consensus') or {}).get('markets') or {}
    spot, perp = ((markets.get(m) or {}).get('median') for m in ('spot', 'perp'))
    fresh = [v for v in (d.get('venues') or {}).values() if v.get('age_seconds', 9999) <= 420 and v.get('oi_usd') is not None]
    hyp = None
    if fresh and oi is not None and price is not None:
        hyp = ('Fiyat artıyor / OI artıyor: risk birikimi.' if price > 0 and oi > 0 else
               'Fiyat düşüyor / OI artıyor: satış baskısında risk birikimi.' if price < 0 and oi > 0 else
               'Fiyat artıyor / OI azalıyor: pozisyon azaltımı; short kapanışı bir olasılık.' if price > 0 else
               'Fiyat düşüyor / OI azalıyor: kaldıraç azaltımı olasılığı.')
    return {'status': 'available' if hyp else 'insufficient_data', 'hypothesis': hyp, 'price_4h_pct': price, 'oi_4h_pct': oi,
            'funding_8h': d.get('funding_8h_weighted'), 'basis_bps': (perp/spot-1)*10000 if spot and perp else None,
            'fresh_oi_venues': len(fresh), 'limitation': 'USD OI includes price effects; asynchronous median basis is not executable. Position identity unproven.'}


def liquidity_change(previous, current, now):
    out = []
    active = set()
    for row in current.get('sources', []):
        key = (row['venue'], row['market'])
        active.add(key)
        before = previous.get(key)
        depth = row.get('bands_bps', {}).get('10', {})
        measured = row.get('status') == 'live' and depth.get('fully_covered') is True
        vals = {k: depth.get(k) for k in ('bid_usd', 'ask_usd')}
        entry = {'venue': key[0], 'market': key[1], 'status': 'warming_up'}
        if measured and before and 5 <= now-before['ts'] <= 120:
            entry.update(status='available', interval_seconds=now-before['ts'], consecutive_observations=before.get('count', 1)+1)
            for k, val in vals.items():
                old = before.get(k)
                entry[k+'_change_pct'] = (val/old-1)*100 if old and val is not None else None
        if measured: previous[key] = {'ts': now, **vals, 'count': entry.get('consecutive_observations', 1)}
        else: previous.pop(key, None); entry['status'] = 'unavailable'
        out.append(entry)
    for key in set(previous)-active: previous.pop(key)
    return {'status': 'available' if any(r['status'] == 'available' for r in out) else 'warming_up', 'sources': out,
            'method': '10bps mid-relative depth changes at sampling times; price movement/fills/cancellations inseparable. Persistence counts observations, not orders; not proof of spoofing.'}


def scenarios(report, now):
    f = report.get('timeframes', {}).get('1h') or {}
    if report.get('assessment', {}).get('blockers') or not f or f.get('gaps'): return []
    high, low, atr = f.get('prior_20_high'), f.get('prior_20_low'), f.get('atr14')
    if not high or not low or not atr or high <= low: return []
    distance = max(atr, (high-low)*.1)
    return [{'direction': side, 'name': name, 'trigger': level, 'invalidation': level-side*distance,
             'created_epoch': now, 'expires_epoch': now+86400, 'status': 'pending', 'target': level+side*2*distance,
             'confirmation': 'Subsequent closed 15m crossing; modeled close entry, no live execution.'}
            for side, name, level in ((1, 'Üst aralık kırılımı', high), (-1, 'Alt aralık kırılımı', low))]


def outcome(s, rows, horizon, fee_bps=5., slippage_bps=5., asof=None):
    asof = rows[-1]['close_ts'] if asof is None and rows else asof
    bars = [b for b in rows if b['ts'] >= s['created_epoch'] and asof is not None and b['close_ts'] <= asof]
    side, previous, triggered = s['direction'], None, None
    for b in bars:
        if b['close_ts'] > s['expires_epoch']: break
        if previous and (previous['close']-s['trigger'])*side <= 0 < (b['close']-s['trigger'])*side:
            triggered = b; break
        previous = b
    if not triggered:
        return {'status': 'expired' if asof and asof >= s['expires_epoch'] else 'pending', 'horizon_seconds': horizon}
    entry, start = triggered['close'], triggered['close_ts']
    if (entry-s['invalidation'])*side <= 0 or (s['target']-entry)*side <= 0:
        return {'status': 'invalid_entry', 'horizon_seconds': horizon}
    end = start+horizon
    after = [b for b in bars if start <= b['ts'] and b['close_ts'] <= end]
    if not after or not contiguous(after, minimum=1) or after[0]['ts'] != start:
        return {'status': 'missing_history', 'horizon_seconds': horizon, 'triggered_epoch': start}
    if after[-1]['close_ts'] < end:
        return {'status': 'awaiting_horizon', 'horizon_seconds': horizon, 'triggered_epoch': start}
    best = worst = 0.
    exit_price, exit_epoch, state = after[-1]['close'], end, 'horizon'
    for b in after:
        stop = b['low'] <= s['invalidation'] if side == 1 else b['high'] >= s['invalidation']
        target = b['high'] >= s['target'] if side == 1 else b['low'] <= s['target']
        best = max(best, (b['high']/entry-1)*side if side == 1 else (b['low']/entry-1)*side)
        worst = min(worst, (b['low']/entry-1)*side if side == 1 else (b['high']/entry-1)*side)
        if stop or target:
            state = 'ambiguous_stop_first' if stop and target else 'invalidated' if stop else 'target'
            exit_price = (min(b['open'], s['invalidation']) if side == 1 else max(b['open'], s['invalidation'])) if stop else s['target']
            exit_epoch = b['close_ts']; break
    gross = (exit_price/entry-1)*side*100
    costs = (fee_bps+slippage_bps)/100*(1+exit_price/entry)
    return {'status': 'evaluated', 'horizon_seconds': horizon, 'triggered_epoch': start, 'exit_epoch': exit_epoch,
            'exit_reason': state, 'entry': entry, 'exit': exit_price, 'gross_pct': gross, 'net_before_funding_pct': gross-costs,
            'funding_pct': None, 'net_pct': None, 'mfe_pct': best*100, 'mae_pct': worst*100,
            'fee_bps_per_side': fee_bps, 'slippage_bps_per_side': slippage_bps,
            'limitation': 'Modeled close entry; stop-first same-bar ambiguity, excursions are bar envelopes. Actual funding unavailable. Not executed PnL.'}


def critic(doc):
    warnings = [{'evidence_id': key, 'reason': item.get('status', 'unknown')} for key, item in doc['layers'].items()
                if item.get('status') not in ('available', 'descriptive_only')]
    warnings += [{'evidence_id': 'assessment', 'reason': s} for s in doc.get('counter_evidence', [])+doc.get('blockers', [])]
    return {'mode': 'deterministic_independent_checks', 'warnings': warnings,
            'abstain': bool(doc.get('blockers')) or doc['layers']['structure']['status'] != 'available'}


def walk_forward(records, minimum=20):
    history, forecasts = [], []
    for r in sorted(records, key=lambda x: x['created_epoch']):
        eligible = [h for h in history if h['exit_epoch'] <= r['created_epoch']]
        group = [h for h in eligible if h.get('regime') == r.get('regime') and h.get('direction') == r.get('direction')]
        if len(group) >= minimum and len(eligible) >= minimum:
            y = float(r['net_before_funding_pct'] > 0)
            p = st.fmean(h['net_before_funding_pct'] > 0 for h in group)
            b = st.fmean(h['net_before_funding_pct'] > 0 for h in eligible)
            forecasts.append(((p-y)**2, (b-y)**2))
        history.append(r)
    return {'samples': len(forecasts), 'status': 'descriptive_only' if forecasts else 'insufficient_samples',
            'brier': st.fmean(p for p, _ in forecasts) if forecasts else None,
            'baseline_brier': st.fmean(b for _, b in forecasts) if forecasts else None, 'live_success_probability': None,
            'method': 'Expanding window; previous labels resolved before forecast. Model selection unvalidated. Costs included; funding excluded.'}
