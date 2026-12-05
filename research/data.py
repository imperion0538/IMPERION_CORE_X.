"""Uzun geçmiş veri indirme + yerel önbellek (research/.cache, git'e girmez).

- BTC, ETH : Binance spot 15m (data-api.binance.vision), 2023-12'den bugüne
- GOLD     : OKX XAU-USDT-SWAP 15m (2025-04'ten bugüne), yalnız CME saatleri
- NASDAQ   : Yahoo NQ=F 1h (~2,4 yıl), yalnız CME saatleri
- Fonlama  : Hyperliquid saatlik fonlama oranı (BTC, ETH)
"""
from __future__ import annotations

import pathlib
import time
from datetime import datetime, timezone

import httpx
import pandas as pd

CACHE = pathlib.Path(__file__).parent / ".cache"
H = {"User-Agent": "Mozilla/5.0 (imperion-research)"}
START = datetime(2023, 12, 1, tzinfo=timezone.utc)


def _ms(d: datetime) -> int:
    return int(d.timestamp() * 1000)


def _frame(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["t", "o", "h", "l", "c", "v"]).astype(float)
    df["t"] = df["t"].astype("int64")
    df = df.drop_duplicates("t").sort_values("t").reset_index(drop=True)
    df.index = pd.to_datetime(df["t"], unit="ms", utc=True)
    return df[["o", "h", "l", "c", "v"]]


def _get(c: httpx.Client, url, params=None, json=None):
    for i in range(5):
        try:
            r = c.post(url, json=json) if json is not None else c.get(url, params=params)
            if r.status_code == 429:
                raise httpx.HTTPError("429")
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError):
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(url)


def binance(sym: str) -> pd.DataFrame:
    rows, start = [], _ms(START)
    with httpx.Client(timeout=30, headers=H) as c:
        while True:
            d = _get(c, "https://data-api.binance.vision/api/v3/klines",
                     {"symbol": sym, "interval": "15m", "startTime": start, "limit": 1000})
            rows += [(x[0], x[1], x[2], x[3], x[4], x[5]) for x in d]
            if len(d) < 1000:
                return _frame(rows)
            start = d[-1][0] + 900_000


def okx(inst: str) -> pd.DataFrame:
    rows, after = [], None
    with httpx.Client(timeout=30, headers=H) as c:
        while True:
            p = {"instId": inst, "bar": "15m", "limit": 100}
            if after:
                p["after"] = after
            d = _get(c, "https://www.okx.com/api/v5/market/history-candles", p).get("data", [])
            if not d:
                break
            rows += [(x[0], x[1], x[2], x[3], x[4], x[5]) for x in d]
            after = d[-1][0]
            if int(after) < _ms(START):
                break
            time.sleep(0.11)
    return _frame(rows)


def yahoo(sym: str, interval: str = "1h", rng: str = "730d") -> pd.DataFrame:
    with httpx.Client(timeout=30, headers=H) as c:
        j = _get(c, f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}", {"interval": interval, "range": rng})
    r = j["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    rows = [(t * 1000, o, h, lo, cl, v or 0) for t, o, h, lo, cl, v in
            zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"]) if None not in (o, h, lo, cl)]
    return _frame(rows)


def hl_funding(coin: str) -> pd.Series:
    out, start = [], _ms(START)
    with httpx.Client(timeout=30, headers=H) as c:
        while True:
            d = _get(c, "https://api.hyperliquid.xyz/info",
                     json={"type": "fundingHistory", "coin": coin, "startTime": start})
            if not d:
                break
            out += [(x["time"], float(x["fundingRate"])) for x in d]
            if len(d) < 500:
                break
            start = d[-1]["time"] + 1
    s = pd.Series({pd.Timestamp(t, unit="ms", tz="UTC").floor("h"): v for t, v in out}).sort_index()
    return s[~s.index.duplicated()]


def cme_mask(idx: pd.DatetimeIndex) -> pd.Series:
    et = idx.tz_convert("America/New_York")
    wd, h = et.weekday, et.hour
    ok = ~((wd == 5) | ((wd == 6) & (h < 18)) | ((wd == 4) & (h >= 17)) | ((wd < 4) & (h == 17)) | ((wd == 6) & (h == 17)))
    return pd.Series(ok, index=idx)


SOURCES = {
    "BTC": lambda: binance("BTCUSDT"),
    "ETH": lambda: binance("ETHUSDT"),
    "GOLD": lambda: okx("XAU-USDT-SWAP"),
    "NASDAQ": lambda: yahoo("NQ=F"),
}
CME = {"GOLD", "NASDAQ"}


def load(key: str, refresh: bool = False) -> pd.DataFrame:
    CACHE.mkdir(exist_ok=True)
    f = CACHE / f"{key}.pkl"
    if f.exists() and not refresh:
        return pd.read_pickle(f)
    df = SOURCES[key]()
    if key in CME:
        df = df[cme_mask(df.index).values]
    df = df[(df["h"] >= df["l"]) & (df["c"] > 0)]
    df.to_pickle(f)
    return df


def funding(coin: str, refresh: bool = False) -> pd.Series:
    CACHE.mkdir(exist_ok=True)
    f = CACHE / f"funding_{coin}.pkl"
    if f.exists() and not refresh:
        return pd.read_pickle(f)
    s = hl_funding(coin)
    s.to_pickle(f)
    return s


if __name__ == "__main__":
    for k in SOURCES:
        t0 = time.time()
        df = load(k, refresh=True)
        print(f"{k}: {len(df)} mum {df.index[0]} → {df.index[-1]} ({time.time() - t0:.0f}s)")
    for c in ("BTC", "ETH"):
        s = funding(c, refresh=True)
        print(f"fonlama {c}: {len(s)} saat {s.index[0]} → {s.index[-1]}")
