"""BTC odaklı çoklu borsa analizi: fiyat, OI, funding, long/short, likidasyon, balina akışı, CVD, Coinbase primi, opsiyon, altcoin uyumu."""
import asyncio, json, math, time
from datetime import datetime, timedelta, timezone
from . import config, db, heatmap, http, orderbook, state, whales
from .derivfeed import overlay_live

UTC = timezone.utc
BN = "https://fapi.binance.com"
WIN = {"1h": 3600, "4h": 14400, "24h": 86400}

async def ticker24h(coin):
    async def load():
        row = await http.get(f"{BN}/fapi/v1/ticker/24hr", {"symbol": coin+"USDT"})
        def value(key):
            v = float(row[key])
            if not math.isfinite(v): raise ValueError("non-finite ticker")
            return v
        return {"last_price": value("lastPrice"), "high": value("highPrice"), "low": value("lowPrice"),
                "volume_base": value("volume"), "volume_quote": value("quoteVolume"),
                "change_pct": value("priceChangePercent"), "open_time_ms": int(row["openTime"]),
                "close_time_ms": int(row["closeTime"]), "source": "Binance USD-M rolling 24h ticker"}
    return await http.cached(f"ticker24h:{coin}", 30, load)


def closed_returns(rows, now_ms):
    valid = {int(r[0]): r for r in rows if int(r[6]) < now_ms
             and math.isfinite(float(r[4])) and float(r[4]) > 0}
    if not valid: raise ValueError("no closed minute candles")
    latest = max(valid)
    if now_ms-int(valid[latest][6]) > 120000: raise ValueError("stale minute candles")
    price = float(valid[latest][4])
    return price, {name: (price/float(valid[latest-minutes*60000][4])-1)*100
                   if latest-minutes*60000 in valid else None for name,minutes in (("1h",60),("4h",240))}


async def price_changes(coin):
    rows, tick = await asyncio.gather(
        http.get(f"{BN}/fapi/v1/klines", {"symbol": coin+"USDT", "interval": "1m", "limit": 242}), ticker24h(coin))
    _, changes = closed_returns(rows, time.time()*1000)
    return tick["last_price"], {**changes, "24h": tick["change_pct"]}

async def deriv(coin):
    async with db.pool.acquire() as c:
        latest = await c.fetch("SELECT DISTINCT ON (venue) venue, ts, price, oi_usd, funding_8h, extra FROM deriv_snap WHERE coin=$1 AND ts > now() - interval '30 minutes' ORDER BY venue, ts DESC", coin)
        past = {}
        for w, s in WIN.items():
            past[w] = await c.fetch("SELECT DISTINCT ON (venue) venue, oi_usd, price FROM deriv_snap WHERE coin=$1 AND ts <= now() - $2::interval AND ts > now() - $2::interval - interval '30 minutes' ORDER BY venue, ts DESC", coin, timedelta(seconds=s))
    venues = {r["venue"]: {"snapshot_utc": r["ts"].isoformat(), "age_seconds": max(0, int((datetime.now(UTC)-r["ts"]).total_seconds())), "price": r["price"], "oi_usd": r["oi_usd"], "funding_8h": r["funding_8h"], **json.loads(r["extra"] or "{}")} for r in latest}
    venues = overlay_live(venues, state.live_deriv, coin, time.time())
    fresh_venues = {k: v for k, v in venues.items() if v.get("field_age_seconds", {}).get("oi_usd", v["age_seconds"]) <= 420 and v.get("oi_usd") is not None}
    tot = sum(v["oi_usd"] or 0 for v in fresh_venues.values())
    oi_chg = {}
    for w, rows in past.items():
        prev = {r["venue"]: r["oi_usd"] for r in rows}
        common = [v for v in fresh_venues if v in prev and prev[v] and fresh_venues[v]["oi_usd"] is not None]
        if common:
            a = sum(venues[v]["oi_usd"] for v in common); b = sum(prev[v] for v in common)
            oi_chg[w] = (a / b - 1) * 100
    known = [v for v in fresh_venues.values() if v["funding_8h"] is not None and v["oi_usd"] and v.get("field_age_seconds", {}).get("funding_8h", v["age_seconds"]) <= 420]
    funding_oi = sum(v["oi_usd"] for v in known)
    fw = sum(v["funding_8h"] * v["oi_usd"] for v in known) / funding_oi if funding_oi else None
    base_changes = {}
    for w, rows in past.items():
        prior = {r["venue"]: r for r in rows}
        common = [v for v in fresh_venues if v in prior and venues[v]["price"] and prior[v]["price"]
                  and venues[v]["oi_usd"] and prior[v]["oi_usd"]]
        before = sum(prior[v]["oi_usd"] / prior[v]["price"] for v in common)
        after = sum(venues[v]["oi_usd"] / venues[v]["price"] for v in common)
        base_changes[w] = {"pct": (after/before-1)*100 if before else None, "venues": common,
                           "method": "OI USD / mark-price proxy; inverse-contract exposure is approximate"}
    return {"venues": venues, "fresh_venues": list(fresh_venues), "oi_total_usd": tot if fresh_venues else None, "oi_change_pct": oi_chg,
            "oi_base_proxy_change": base_changes, "funding_covered_oi_usd": funding_oi, "funding_8h_weighted": fw, "funding_ann_pct": fw * 3 * 365 * 100 if fw is not None else None}

async def flows(coin):
    out = {}
    end = datetime.now(UTC).replace(second=0, microsecond=0)
    async with db.pool.acquire() as c:
        for w, s in WIN.items():
            iv = timedelta(seconds=s)
            liq = await c.fetch("SELECT venue, side, sum(usd) usd, count(*) n FROM liquidations WHERE coin=$1 AND ts > now() - $2::interval GROUP BY venue, side", coin, iv)
            cvd = await c.fetch("SELECT venue,market,count(*) minutes,max(ts) last_minute,sum(buy_usd) b,sum(sell_usd) s FROM trades_1m WHERE coin=$1 AND ts >= $2 AND ts < $3 GROUP BY venue,market", coin, end-iv, end)
            wh = await c.fetch("SELECT side, sum(usd) usd, count(*) n FROM whale_trades WHERE coin=$1 AND ts > now() - $2::interval GROUP BY side", coin, iv)
            L = {"long": 0.0, "short": 0.0, "by_venue": {}}
            for r in liq:
                L[r["side"]] += r["usd"]; L["by_venue"].setdefault(r["venue"], {})[r["side"]] = r["usd"]
            C,comparable = {},{}
            for r in cvd:
                group = C.setdefault(r["market"],{"buy":0.,"sell":0.,"delta":0.})
                group["buy"] += r["b"];group["sell"] += r["s"];group["delta"] += r["b"]-r["s"]
                if r["minutes"]/(s//60) >= .8 and (end-r["last_minute"]).total_seconds() <= 120:
                    group = comparable.setdefault(r["market"],{"delta":0.,"sources":0})
                    group["delta"] += r["b"]-r["s"];group["sources"] += 1
            W = {r["side"]: {"usd": r["usd"], "n": r["n"]} for r in wh}
            coverage = await whales.coverage(c, coin, end - iv, end)
            out[w] = {"coverage": coverage, "liquidations": L, "cvd": C, "comparable_cvd": comparable, "whales": {"buy_usd": W.get("buy", {}).get("usd", 0), "sell_usd": W.get("sell", {}).get("usd", 0),
                                                            "buy_n": W.get("buy", {}).get("n", 0), "sell_n": W.get("sell", {}).get("n", 0),
                                                            "net_usd": W.get("buy", {}).get("usd", 0) - W.get("sell", {}).get("usd", 0)}}
    return out

def coinbase_premium(coin):
    cb = state.last_price.get(("coinbase", "spot", coin)); bn = state.last_price.get(("binance", "spot", coin))
    if not cb or not bn or time.time() - cb[1] > 30 or time.time() - bn[1] > 30 or abs(cb[1]-bn[1]) > 10: return None
    return (cb[0] / bn[0] - 1) * 100

async def options(coin):
    async with db.pool.acquire() as c:
        r = await c.fetchrow("SELECT ts, data FROM options_snap WHERE coin=$1 ORDER BY ts DESC LIMIT 1", coin)
    if r is None:
        return None
    age = max(0, int((datetime.now(UTC) - r["ts"]).total_seconds()))
    return {**json.loads(r["data"]), "snapshot_utc": r["ts"].isoformat(),
            "age_seconds": age, "stale": age > 1800}

def aligned_correlation(base, other):
    by = lambda rows: {int(r[0]): float(r[4]) for r in rows if math.isfinite(float(r[4])) and float(r[4]) > 0}
    b,c = by(base),by(other)
    ts = sorted(set(b)&set(c))
    if len(ts) < 25 or any(y-x != 3600000 for x,y in zip(ts,ts[1:])): return None
    rb = [b[y]/b[x]-1 for x,y in zip(ts,ts[1:])]
    ra = [c[y]/c[x]-1 for x,y in zip(ts,ts[1:])]
    mb,ma = sum(rb)/len(rb),sum(ra)/len(ra)
    cov = sum((x-mb)*(y-ma) for x,y in zip(rb,ra))/len(rb)
    vb = sum((x-mb)**2 for x in rb)/len(rb); va = sum((x-ma)**2 for x in ra)/len(ra)
    return {"corr": max(-1,min(1,cov/math.sqrt(vb*va))) if vb and va else None, "beta": cov/vb if vb else None,
            "chg_24h_pct": (c[ts[-1]]/c[ts[-25]]-1)*100, "base_chg_24h_pct": (b[ts[-1]]/b[ts[-25]]-1)*100,
            "samples": len(rb), "start_ms": ts[0], "end_ms": ts[-1], "method": "Timestamp-aligned closed hourly simple returns; gaps rejected."}


async def alts(base="BTC", hours=168):
    async def build():
        async def k(sym):
            try:
                rows = await http.get(f"{BN}/fapi/v1/klines", {"symbol": sym, "interval": "1h", "limit": hours+2})
                return [r for r in rows if int(r[6]) < time.time()*1000]
            except Exception: return []
        syms = [base]+[a for a in config.ALTS if a != base]
        names = {a: ("1000PEPEUSDT" if a == "PEPE" else a+"USDT") for a in syms}
        rows = dict(zip(syms,await asyncio.gather(*(k(names[a]) for a in syms))))
        if not rows[base]: return []
        out = []
        for coin in syms[1:]:
            result = aligned_correlation(rows[base],rows[coin])
            if result: out.append({"coin": coin, **result})
        return sorted(out,key=lambda x: -(x["corr"] if x["corr"] is not None else -2))
    return await http.cached(f"alts:{base}:{hours}",600,build)

def summarize(a):
    """Verileri betimleyen kısa Türkçe maddeler (yorum değil, tavsiye değil)."""
    s = []
    p = a["price_change_pct"]
    s.append("Fiyat: " + ", ".join(f"{k} {v:+.2f}%" if v is not None else f"{k} veri yok" for k,v in p.items()) + ". 1h/4h kapalı dakika kapanışları; 24h borsanın kayan penceresi.")
    oc = a["derivatives"]["oi_change_pct"]
    if "4h" in oc:
        d = "artıyor" if oc["4h"] > 0.5 else "azalıyor" if oc["4h"] < -0.5 else "yatay"
        s.append(f"İzlenen borsalarda USD cinsinden OI 4 saatte {oc['4h']:+.2f}% ({d}). "
                 "Fiyat etkisi ayrıştırılmadığı için kontrat miktarındaki değişim bu ölçümden çıkarılamaz.")
    fa = a["derivatives"]["funding_ann_pct"]
    if fa is not None:
        s.append(f"OI ağırlıklı funding yıllık {fa:+.1f}%: " + ("long tarafı ödeme yapar; pozisyon sahipliği bilinmez." if fa > 0 else "short tarafı ödeme yapar; pozisyon sahipliği bilinmez." if fa < 0 else "nötr."))
    f4 = a["flows"]["4h"]
    L = f4["liquidations"]
    if L["long"] is not None and L["short"] is not None and L["long"] + L["short"] > 0:
        s.append(f"Son 4 saatte likidasyon: long ${L['long']/1e6:.1f}M, short ${L['short']/1e6:.1f}M.")
    coverage = f4["coverage"]
    if coverage["sources"]:
        most = max(source["observed_minutes"] for source in coverage["sources"])
        s.append(f"4 saatlik işlem verisi: en çok veri sağlayan kaynakta {most}/{coverage['expected_minutes']} dakika gözlendi.")
    else:
        s.append("4 saatlik pencerede henüz dakikalık işlem kaydı yok.")
    w = f4["whales"]
    if w:
        s.append(f"Büyük işlemler (4s): alım ${w['buy_usd']/1e6:.1f}M, satım ${w['sell_usd']/1e6:.1f}M, net ${w['net_usd']/1e6:+.1f}M.")
    for m, lbl in (("spot", "Spot"), ("perp", "Perp")):
        if m in f4["cvd"]: s.append(f"{lbl} CVD (4s): ${f4['cvd'][m]['delta']/1e6:+.1f}M.")
    if a.get("coinbase_premium_pct") is not None:
        cp = a["coinbase_premium_pct"]; s.append(f"Coinbase USD ile Binance USDT spot son işlem fiyat farkı %{cp:+.3f}. USD/USDT kur etkisi dahil.")
    h = a.get("heatmap_24h")
    if h and h.get("clusters"):
        lo = min([c for c in h["clusters"] if c["side"] == "long"], key=lambda c: abs(c["dist_pct"]), default=None)
        hi = min([c for c in h["clusters"] if c["side"] == "short"], key=lambda c: abs(c["dist_pct"]), default=None)
        if lo and hi: s.append(f"Varsayımsal kaldıraç modelindeki en yakın kümeler (gerçekleşen tasfiye değildir): aşağıda ${lo['price']:,.0f} ({lo['dist_pct']:+.1f}%), yukarıda ${hi['price']:,.0f} ({hi['dist_pct']:+.1f}%).")
    ob = a.get("orderbook")
    if ob:
        b1 = ob["bands"]["1"]
        s.append(f"Emir defteri ±%1: alış ${b1['bid_usd']/1e6:.1f}M, satış ${b1['ask_usd']/1e6:.1f}M (dengesizlik {b1['imbalance']:+.2f}).")
        bw, aw = ob["walls"]["bid"][:1], ob["walls"]["ask"][:1]
        if bw and aw:
            s.append(f"En büyük defter duvarları: alış ${bw[0]['price']:,.0f} ({bw[0]['dist_pct']:+.1f}%, ${bw[0]['usd']/1e6:.1f}M), satış ${aw[0]['price']:,.0f} ({aw[0]['dist_pct']:+.1f}%, ${aw[0]['usd']/1e6:.1f}M).")
    o = a.get("options")
    if o and not o.get("stale") and o.get("expiries"):
        dvol = f"{o['dvol']:.1f}" if o.get("dvol") is not None else "veri yok"
        e = o["expiries"][0]; ratio = f"{e['put_call']:.2f}" if e.get("put_call") is not None else "veri yok"
        s.append(f"En yakın büyük opsiyon vadesi {e['expiry']}: max pain ${e['max_pain']:,.0f}, put/call {ratio}. DVOL {dvol}.")
    return s

async def price_structure(coin):
    async def frame(interval):
        rows = await http.get(f"{BN}/fapi/v1/klines", {
            "symbol": coin + "USDT", "interval": interval, "limit": 25,
        })
        now_ms = time.time() * 1000
        closed = [row for row in rows if row[6] < now_ms]
        if len(closed) < 2:
            return None
        last = closed[-1]
        earlier = closed[:-1]
        return {
            "closed_at_utc": datetime.fromtimestamp(last[6] / 1000, UTC).isoformat(),
            "open": float(last[1]), "high": float(last[2]), "low": float(last[3]), "close": float(last[4]),
            "prior_range_high": max(float(row[2]) for row in earlier),
            "prior_range_low": min(float(row[3]) for row in earlier),
            "prior_range_bars": len(earlier),
        }

    intervals = ("15m", "1h", "4h")
    results = await asyncio.gather(*(frame(interval) for interval in intervals), return_exceptions=True)
    return {
        "source": "Binance USD-M perpetual",
        "frames": {interval: result if isinstance(result, dict) else None
                   for interval, result in zip(intervals, results)},
    }


async def analysis(coin="BTC"):
    async def build():
        jobs = {"price": price_changes(coin), "derivatives": deriv(coin), "flows": flows(coin),
                "options": options(coin), "heatmap": heatmap.model(coin,"24h"), "structure": price_structure(coin),
                "depth": orderbook.latest(coin), "market24h": ticker24h(coin)}
        values = await asyncio.gather(*(asyncio.wait_for(j,25) for j in jobs.values()),return_exceptions=True)
        parts = dict(zip(jobs,values))
        status = {k: "error" if isinstance(v,Exception) else "missing" if v is None else "available" for k,v in parts.items()}
        parts = {k:v for k,v in parts.items() if v is not None and not isinstance(v,Exception)}
        price,chg = parts.get("price",(None,{"1h":None,"4h":None,"24h":None}))
        der = parts.get("derivatives",{"venues":{},"oi_total_usd":None,"oi_change_pct":{},"funding_ann_pct":None,"funding_8h_weighted":None})
        fl = parts.get("flows",{w:{"liquidations":{"long":None,"short":None},"cvd":{},"whales":{},"coverage":{"sources":[],"expected_minutes":s//60}} for w,s in WIN.items()})
        opt,hm,depth = parts.get("options"),parts.get("heatmap"),parts.get("depth")
        a = {"coin":coin,"generated_utc":datetime.now(UTC).isoformat(),"price":price,"price_change_pct":chg,
             "source_status":status,"market24h":parts.get("market24h"),
             "orderbook":depth if depth and not depth.get("stale") else None,
             "price_structure":parts.get("structure"),"derivatives":der,"flows":fl,"coinbase_premium_pct":coinbase_premium(coin),
             "options":opt,"heatmap_24h":{**hm,"estimated":True} if hm else {"clusters":[],"venues_used":{},"price":None,"generated_utc":None,"estimated":True}}
        if opt and opt.get("stale"): status["options"] = "stale"
        if depth and depth.get("stale"): status["depth"] = "stale"
        a["summary"] = summarize(a)
        return a
    return await http.cached(f"analysis:{coin}", 30, build)


async def cvd_series(coin, hours=24):
    """Grafik için CVD serisi: 24 saate kadar 5 dakikalık, daha uzunsa saatlik kovalar."""
    bucket = "5 minutes" if hours <= 24 else "1 hour"
    async with db.pool.acquire() as c:
        rows = await c.fetch(f"""
            SELECT date_bin('{bucket}', ts, '2000-01-01') t, market, sum(buy_usd) - sum(sell_usd) delta,
                   avg(close) FILTER (WHERE venue = 'binance' AND market = 'perp') px
            FROM trades_1m WHERE coin=$1 AND ts > now() - $2::interval GROUP BY 1, 2 ORDER BY 1""", coin, timedelta(hours=hours))
    px = {r["t"]: r["px"] for r in rows if r["px"]}
    return [{"t": r["t"], "market": r["market"], "delta": r["delta"], "price": px.get(r["t"])} for r in rows]
