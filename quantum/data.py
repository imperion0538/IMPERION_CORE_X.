"""Veri katmanı (anahtarsız, ücretsiz kaynaklar).

- BTC, ETH: Coinbase Exchange spot (BTC-USD, ETH-USD) — gerçek işlem hacmiyle.
- Nasdaq 100, Altın: Yahoo Finance, CME vadeli kontratları (NQ=F, GC=F).
4 saatlik mumlar 1 saatlikten UTC 4 saatlik bloklarla üretilir.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
import numpy as np

from .config import MARKETS, Market

INTERVAL_MS = {
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}


@dataclass
class Candles:
    t: np.ndarray  # açılış zamanı (ms, UTC)
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    v: np.ndarray

    def __len__(self) -> int:
        return len(self.c)

    def closed(self, now_ms: int, interval: str) -> "Candles":
        """Henüz kapanmamış son mumu at."""
        if len(self) and self.t[-1] + INTERVAL_MS[interval] > now_ms:
            return Candles(self.t[:-1], self.o[:-1], self.h[:-1], self.l[:-1], self.c[:-1], self.v[:-1])
        return self

    def tail(self, n: int) -> "Candles":
        return Candles(self.t[-n:], self.o[-n:], self.h[-n:], self.l[-n:], self.c[-n:], self.v[-n:])


def _from_rows(rows: list[tuple]) -> Candles:
    """rows: (t_ms, o, h, l, c, v) — zamana göre sıralar, tekrarları atar."""
    rows = sorted({int(r[0]): r for r in rows}.values(), key=lambda r: r[0])
    if not rows:
        e = np.array([], dtype=float)
        return Candles(np.array([], dtype=np.int64), e, e, e, e, e)
    a = np.array(rows, dtype=float)
    return Candles(a[:, 0].astype(np.int64), a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5])


def resample(cd: Candles, interval: str) -> Candles:
    """Daha büyük zaman dilimine topla (UTC hizalı)."""
    step = INTERVAL_MS[interval]
    if not len(cd):
        return cd
    keys = cd.t // step
    out = []
    start = 0
    for i in range(1, len(cd) + 1):
        if i == len(cd) or keys[i] != keys[start]:
            s = slice(start, i)
            out.append((int(keys[start] * step), cd.o[start], cd.h[s].max(), cd.l[s].min(), cd.c[i - 1], cd.v[s].sum()))
            start = i
    return _from_rows(out)


class MarketData:
    COINBASE = "https://api.exchange.coinbase.com/products/{sym}/candles"
    YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
    CB_GRAN = {"5m": 300, "15m": 900, "1h": 3600, "1d": 86400}
    YH_RANGE = {"5m": "5d", "15m": "60d", "1h": "180d", "1d": "2y"}

    def __init__(self, timeout: float = 20.0):
        self._client = httpx.AsyncClient(timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (imperion-quantum)"})
        self._sem = asyncio.Semaphore(5)
        self._cache: dict[tuple, tuple[float, Candles]] = {}

    @property
    def http(self) -> httpx.AsyncClient:
        return self._client

    async def close(self) -> None:
        await self._client.aclose()

    async def _get(self, url: str, params: dict, retries: int = 3):
        delay = 1.0
        for attempt in range(retries):
            try:
                async with self._sem:
                    r = await self._client.get(url, params=params)
                if r.status_code == 429:
                    raise httpx.HTTPStatusError("rate limited", request=r.request, response=r)
                r.raise_for_status()
                return r.json()
            except (httpx.HTTPError, ValueError):
                if attempt == retries - 1:
                    raise
                await asyncio.sleep(delay)
                delay *= 2

    async def candles(self, market: str | Market, interval: str, bars: int) -> Candles:
        mk = market if isinstance(market, Market) else MARKETS[market]
        base_iv = "1h" if interval == "4h" else interval
        base_bars = bars * 4 if interval == "4h" else bars
        key = (mk.key, base_iv, base_bars)
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < 60:  # 1 dk önbellek (aynı taramada tekrar istek yok)
            cd = hit[1]
        else:
            if mk.source == "coinbase":
                cd = await self._coinbase(mk.symbol, base_iv, base_bars)
            else:
                cd = await self._yahoo(mk.symbol, base_iv)
            self._cache[key] = (time.time(), cd)
        if interval == "4h":
            cd = resample(cd, "4h")
        return cd.tail(bars) if len(cd) > bars else cd

    async def _coinbase(self, sym: str, interval: str, bars: int) -> Candles:
        g = self.CB_GRAN[interval]
        end = int(time.time())
        windows = []
        remaining = bars + 2
        while remaining > 0:
            n = min(300, remaining)
            windows.append((end - n * g, end))
            end -= n * g
            remaining -= n

        async def one(s: int, e: int):
            iso = lambda x: datetime.fromtimestamp(x, timezone.utc).isoformat()  # noqa: E731
            return await self._get(self.COINBASE.format(sym=sym), {"granularity": g, "start": iso(s), "end": iso(e)})

        parts = await asyncio.gather(*(one(s, e) for s, e in windows))
        rows = [(int(x[0]) * 1000, x[3], x[2], x[1], x[4], x[5]) for p in parts for x in (p or [])]
        return _from_rows(rows)

    async def _yahoo(self, sym: str, interval: str) -> Candles:
        d = await self._get(self.YAHOO.format(sym=sym), {"interval": interval, "range": self.YH_RANGE[interval]})
        res = d["chart"]["result"][0]
        ts = res.get("timestamp") or []
        q = res["indicators"]["quote"][0]
        rows = []
        for i, t in enumerate(ts):
            o, h, lo, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
            if None in (o, h, lo, c):
                continue
            rows.append((int(t) * 1000, o, h, lo, c, q["volume"][i] or 0.0))
        return _from_rows(rows)


class NewsCalendar:
    """Yüksek etkili ABD haberleri (ForexFactory haftalık JSON, ücretsiz). Erişilemezse filtre pasif kalır."""

    URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

    def __init__(self):
        self._events: list[tuple[float, str]] = []
        self._fetched = 0.0
        self.ok = False

    async def refresh(self, client: httpx.AsyncClient) -> None:
        if time.time() - self._fetched < 3600:
            return
        self._fetched = time.time()
        try:
            r = await client.get(self.URL, timeout=15)
            r.raise_for_status()
            ev = []
            for e in r.json():
                if e.get("impact") != "High" or e.get("country") != "USD":
                    continue
                try:
                    ts = datetime.fromisoformat(e["date"]).timestamp()
                except (KeyError, ValueError):
                    continue
                ev.append((ts, e.get("title", "Haber")))
            self._events = sorted(ev)
            self.ok = True
        except Exception:  # noqa: BLE001 — haber kaynağı opsiyonel
            self.ok = False

    def blocking(self, now: float | None = None, window_min: int = 30) -> str | None:
        now = now or time.time()
        for ts, title in self._events:
            if abs(ts - now) <= window_min * 60:
                return title
        return None

    def upcoming(self, hours: int = 24, now: float | None = None) -> list[tuple[float, str]]:
        now = now or time.time()
        return [(ts, t) for ts, t in self._events if now <= ts <= now + hours * 3600]
