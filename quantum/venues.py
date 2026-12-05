"""Borsa bağlayıcıları (anahtarsız public market-data API'leri).

Her bağlayıcı `fetch(md, feed, interval, since_ms)` → [(t_ms, o, h, l, c, v), ...] döndürür
(since_ms'den bugüne). Erişim engeli / sembol yoksa hata fırlatır; birleştirici o kaynağı atlar.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .config import Feed

if TYPE_CHECKING:  # pragma: no cover
    from .data import MarketData

IV_MS = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000}


def _now_ms() -> int:
    return int(time.time() * 1000)


# ---------------------------------------------------------------- Coinbase
async def coinbase_spot(md: "MarketData", f: Feed, iv: str, since: int) -> list[tuple]:
    g = IV_MS[iv] // 1000
    url = f"https://api.exchange.coinbase.com/products/{f.symbol}/candles"
    end = _now_ms() // 1000 + g
    start = since // 1000
    windows = []
    while end > start:
        s = max(start, end - 300 * g)
        windows.append((s, end))
        end = s
    iso = lambda x: datetime.fromtimestamp(x, timezone.utc).isoformat()  # noqa: E731
    rows = []
    for s, e in windows:
        for x in await md.get(url, {"granularity": g, "start": iso(s), "end": iso(e)}, venue="coinbase") or []:
            rows.append((int(x[0]) * 1000, x[3], x[2], x[1], x[4], x[5]))
    return rows


CB_ADV = "https://api.coinbase.com/api/v3/brokerage/market"
CB_GRAN = {"5m": "FIVE_MINUTE", "15m": "FIFTEEN_MINUTE", "1h": "ONE_HOUR"}


async def coinbase_deriv(md: "MarketData", f: Feed, iv: str, since: int) -> list[tuple]:
    """Coinbase Derivatives (CDE). Sembol ön ekidir (BIP, ETP, GOL, PAU); en hacimli kontrat seçilir."""
    pid = await md.resolve("coinbase_cde", f.symbol, _cde_product)
    g = IV_MS[iv] // 1000
    end = _now_ms() // 1000 + g
    start = since // 1000
    rows = []
    while end > start:
        s = max(start, end - 340 * g)
        d = await md.get(f"{CB_ADV}/products/{pid}/candles",
                         {"granularity": CB_GRAN[iv], "start": s, "end": end}, venue="coinbase")
        for x in d.get("candles", []):
            rows.append((int(x["start"]) * 1000, float(x["open"]), float(x["high"]), float(x["low"]),
                         float(x["close"]), float(x["volume"])))
        end = s
    return rows


async def _cde_product(md: "MarketData", prefix: str) -> str:
    d = await md.get(f"{CB_ADV}/products", {"product_type": "FUTURE", "limit": 500}, venue="coinbase")
    best, vol = None, -1.0
    for p in d.get("products", []):
        if not p["product_id"].startswith(prefix + "-") or not p.get("price"):
            continue
        v = float(p.get("volume_24h") or 0)
        if v > vol:
            best, vol = p["product_id"], v
    if not best:
        raise RuntimeError(f"Coinbase vadeli kontrat bulunamadı: {prefix}")
    return best


# ---------------------------------------------------------------- Binance
async def binance(md: "MarketData", f: Feed, iv: str, since: int) -> list[tuple]:
    if f.kind == "spot":
        bases, path, limit = ("https://data-api.binance.vision", "https://api.binance.com"), "/api/v3/klines", 1000
    else:
        bases, path, limit = ("https://fapi.binance.com",), "/fapi/v1/klines", 1500
    err: Exception | None = None
    for base in bases:
        try:
            rows, start = [], since
            while True:
                d = await md.get(base + path, {"symbol": f.symbol, "interval": iv, "startTime": start,
                                               "limit": limit}, venue="binance", retries=1)
                rows += [(int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])) for x in d]
                if len(d) < limit:
                    return rows
                start = int(d[-1][0]) + IV_MS[iv]
        except Exception as e:  # noqa: BLE001 — sıradaki uç noktayı dene
            err = e
    raise err or RuntimeError("binance")


# ---------------------------------------------------------------- OKX
OKX_BAR = {"5m": "5m", "15m": "15m", "1h": "1H"}


async def okx(md: "MarketData", f: Feed, iv: str, since: int) -> list[tuple]:
    base = "https://www.okx.com/api/v5/market"
    d = await md.get(f"{base}/candles", {"instId": f.symbol, "bar": OKX_BAR[iv], "limit": 300}, venue="okx")
    data = list(d.get("data", []))
    while data and int(data[-1][0]) > since:
        h = await md.get(f"{base}/history-candles", {"instId": f.symbol, "bar": OKX_BAR[iv], "limit": 100,
                                                    "after": data[-1][0]}, venue="okx")
        page = h.get("data", [])
        if not page:
            break
        data += page
    if not data and d.get("code") not in ("0", 0):
        raise RuntimeError(f"OKX {f.symbol}: {d.get('msg')}")
    return [(int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5]))
            for x in data if int(x[0]) >= since]


# ---------------------------------------------------------------- Bybit
BYBIT_IV = {"5m": "5", "15m": "15", "1h": "60"}


async def bybit(md: "MarketData", f: Feed, iv: str, since: int) -> list[tuple]:
    cat = "spot" if f.kind == "spot" else "linear"
    rows, end = [], _now_ms() + IV_MS[iv]
    while end > since:
        d = await md.get("https://api.bybit.com/v5/market/kline",
                         {"category": cat, "symbol": f.symbol, "interval": BYBIT_IV[iv], "limit": 1000,
                          "start": since, "end": end}, venue="bybit", retries=1)
        lst = (d.get("result") or {}).get("list") or []
        if not lst:
            if d.get("retCode") not in (0, None):
                raise RuntimeError(f"Bybit {f.symbol}: {d.get('retMsg')}")
            break
        rows += [(int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])) for x in lst]
        end = int(lst[-1][0]) - 1
        if len(lst) < 1000:
            break
    return rows


# ---------------------------------------------------------------- Hyperliquid
HL_INFO = "https://api.hyperliquid.xyz/info"


async def _hl_spot_coin(md: "MarketData", token: str) -> str:
    meta = await md.post(HL_INFO, {"type": "spotMeta"}, venue="hyperliquid")
    idx = {t["index"]: t["name"] for t in meta["tokens"]}
    for u in meta["universe"]:
        base, quote = u["tokens"]
        if idx.get(base) == token and idx.get(quote) == "USDC":
            return u["name"]
    raise RuntimeError(f"Hyperliquid spot çifti bulunamadı: {token}/USDC")


async def hyperliquid(md: "MarketData", f: Feed, iv: str, since: int) -> list[tuple]:
    coin = f.symbol if f.kind != "spot" else await md.resolve("hl_spot", f.symbol, _hl_spot_coin)
    rows, start = [], since
    while True:
        d = await md.post(HL_INFO, {"type": "candleSnapshot", "req": {"coin": coin, "interval": iv,
                                                                       "startTime": start, "endTime": _now_ms()}},
                          venue="hyperliquid")
        rows += [(int(x["t"]), float(x["o"]), float(x["h"]), float(x["l"]), float(x["c"]), float(x["v"])) for x in d]
        if len(d) < 5000:
            return rows
        start = int(d[-1]["t"]) + IV_MS[iv]


# ---------------------------------------------------------------- Gemini
GEMINI_TF = {"5m": "5m", "15m": "15m", "1h": "1hr"}


async def gemini(md: "MarketData", f: Feed, iv: str, since: int) -> list[tuple]:
    d = await md.get(f"https://api.gemini.com/v2/candles/{f.symbol}/{GEMINI_TF[iv]}", {}, venue="gemini")
    return [(int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])) for x in d
            if int(x[0]) >= since]


# ---------------------------------------------------------------- Yahoo (yedek, gecikmeli)
YH_RANGE = {"5m": "5d", "15m": "60d", "1h": "180d"}


async def yahoo(md: "MarketData", f: Feed, iv: str, since: int) -> list[tuple]:
    d = await md.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{f.symbol}",
                     {"interval": iv, "range": YH_RANGE[iv]}, venue="yahoo")
    res = d["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    rows = []
    for i, t in enumerate(res.get("timestamp") or []):
        o, h, lo, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, lo, c) or int(t) * 1000 < since:
            continue
        rows.append((int(t) * 1000, o, h, lo, c, q["volume"][i] or 0.0))
    return rows


FETCHERS = {
    ("coinbase", "spot"): coinbase_spot, ("coinbase", "vadeli"): coinbase_deriv,
    ("binance", "spot"): binance, ("binance", "vadeli"): binance,
    ("okx", "spot"): okx, ("okx", "vadeli"): okx,
    ("bybit", "spot"): bybit, ("bybit", "vadeli"): bybit,
    ("hyperliquid", "spot"): hyperliquid, ("hyperliquid", "vadeli"): hyperliquid,
    ("gemini", "spot"): gemini, ("gemini", "vadeli"): gemini,
    ("yahoo", "vadeli"): yahoo,
}
