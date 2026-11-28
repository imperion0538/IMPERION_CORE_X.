"""Deribit zinciri için vade bazlı ödeme ve duyarlılık ölçümleri."""
from collections import defaultdict
from math import erf, exp, log, pi, sqrt

YEAR = 365 * 86400


def greeks(forward, strike, iv, seconds, rate, side):
    """Black-76: forward deltası/gamması, IV puanı başına vega, gün başına theta."""
    t = seconds / YEAR
    root = sqrt(t)
    d1 = (log(forward / strike) + iv * iv * t / 2) / (iv * root)
    d2 = d1 - iv * root
    discount = exp(-rate * t)
    sign = 1 if side == "C" else -1

    def cdf(x):
        return (1 + erf(x / sqrt(2))) / 2

    density = exp(-d1 * d1 / 2) / sqrt(2 * pi)
    premium = discount * sign * (forward * cdf(sign * d1) - strike * cdf(sign * d2))
    return {
        "delta": discount * sign * cdf(sign * d1),
        "gamma": discount * density / (forward * iv * root),
        "vega": discount * forward * density * root / 100,
        "theta": (rate * premium - discount * forward * density * iv / (2 * root)) / 365,
    }


def expiry_metrics(rows, spot, seconds):
    sides = defaultdict(lambda: {"call_oi": 0.0, "put_oi": 0.0, "signed_gex_usd_1pct": 0.0})
    weighted = dict.fromkeys(("delta", "gamma", "vega", "theta"), 0.0)
    gross = covered = 0.0
    for row in rows:
        strike, side, oi = row["strike"], row["side"], row["oi"]
        block = sides[strike]
        block["call_oi" if side == "C" else "put_oi"] += oi
        forward, iv = row["forward"], row["iv"]
        if oi <= 0 or forward <= 0 or iv <= 0:
            continue
        values = greeks(forward, strike, iv, seconds, row["rate"], side)
        covered += oi
        for name, value in values.items():
            weighted[name] += value * oi
        exposure = values["gamma"] * oi * spot ** 2 * .01
        gross += exposure
        block["signed_gex_usd_1pct"] += exposure if side == "C" else -exposure

    strikes = sorted(sides)
    call_oi = sum(b["call_oi"] for b in sides.values())
    put_oi = sum(b["put_oi"] for b in sides.values())
    total = call_oi + put_oi

    def payout(settlement):
        return sum(b["call_oi"] * max(0, settlement - k) + b["put_oi"] * max(0, k - settlement)
                   for k, b in sides.items())

    curve = [{"strike": strike, "intrinsic_payout_usd": payout(strike), **sides[strike]} for strike in strikes]
    pain = min(curve, key=lambda x: x["intrinsic_payout_usd"])
    return {
        "oi_usd": total * spot, "call_oi": call_oi, "put_oi": put_oi,
        "put_call": put_oi / max(1e-9, call_oi),
        "max_pain": pain["strike"], "max_pain_payout_usd": pain["intrinsic_payout_usd"],
        "max_pain_distance_pct": (pain["strike"] / spot - 1) * 100,
        "payout_at_index_usd": payout(spot),
        "gex_gross_usd_1pct": gross if covered else None,
        "gex_signed_proxy_usd_1pct": sum(b["signed_gex_usd_1pct"] for b in sides.values()) if covered else None,
        "greeks_oi_coverage_pct": covered / total * 100 if total else 0,
        "greeks_oi_weighted": {name: value / covered for name, value in weighted.items()} if covered else None,
        "top_strike_gex": sorted(curve, key=lambda x: abs(x["signed_gex_usd_1pct"]), reverse=True)[:5] if covered else [],
        "strike_profile": curve,
    }


def volatility_surface(by_expiry, now):
    """Nearest listed 25-delta IV, model-delta convention and strike-distance limits."""
    out = []
    for expiry, rows in sorted(by_expiry.items()):
        seconds = (expiry-now).total_seconds()
        if seconds <= 0: continue
        valid = []
        for r in rows:
            if not all(__import__('math').isfinite(r[k]) for k in ('forward', 'strike', 'iv', 'oi', 'rate')): continue
            if min(r['forward'], r['strike'], r['iv'], r['oi']) <= 0: continue
            delta = greeks(r['forward'], r['strike'], r['iv'], seconds, r['rate'], r['side'])['delta']
            valid.append({**r, 'delta': delta})
        calls = [r for r in valid if r['side'] == 'C']
        puts = [r for r in valid if r['side'] == 'P']
        call = min(calls, key=lambda r: abs(r['delta']-.25)) if calls else None
        put = min(puts, key=lambda r: abs(r['delta']+.25)) if puts else None
        call = call if call and abs(call['delta']-.25) <= .08 else None
        put = put if put and abs(put['delta']+.25) <= .08 else None
        atm = min(valid, key=lambda r: abs(log(r['strike']/r['forward']))) if valid else None
        atm = atm if atm and abs(log(atm['strike']/atm['forward'])) <= .05 else None
        total = sum(r['oi'] for r in rows)
        out.append({'expiry': expiry.isoformat(), 'days': seconds/86400, 'status': 'available' if call and put and atm else 'partial',
                    'atm_iv_pct': atm['iv']*100 if atm else None,
                    'call_25delta_iv_pct': call['iv']*100 if call else None, 'put_25delta_iv_pct': put['iv']*100 if put else None,
                    'put_minus_call_skew_vol_points': (put['iv']-call['iv'])*100 if call and put else None,
                    'model_delta_call': call['delta'] if call else None, 'model_delta_put': put['delta'] if put else None,
                    'iv_oi_coverage_pct': sum(r['oi'] for r in valid)/total*100 if total else None})
    return {'status': 'available' if out else 'unavailable', 'maturities': out,
            'method': 'Deribit observed mark IV, nearest listed strike; Black-76 model delta (not exchange delta). Delta tolerance 0.08; ATM log-moneyness tolerance 0.05. Skew=put IV minus call IV. No interpolation.'}
