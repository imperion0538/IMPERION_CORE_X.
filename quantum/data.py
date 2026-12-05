"""Veri katmanı: Hyperliquid public info API (anahtarsız).

E8 hesabı Hyperliquid perpetuals üzerinde çalıştığı için fiyatlar E8 ile aynı kaynaktan gelir.
BTC / ETH ana dex; Nasdaq (xyz:XYZ100) ve Altın (xyz:GOLD) HIP-3 "xyz" dex'inde.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import httpx
import numpy as np

INFO_URL = "https://api.hyperliquid.xyz/info"

INTERVAL_MS = {
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}


@dataclass
class Candles:
    t: np.ndarray  # açılış zamanı (ms)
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


@dataclass
class AssetCtx:
    mark: float
    oracle: float
    funding: float
    open_interest: float
    prev_day: float
    day_volume_usd: float
    sz_decimals: int
    max_leverage: int


class HyperliquidClient:
    def __init__(self, timeout: float = 20.0):
        self._client = httpx.AsyncClient(timeout=timeout, headers={"Content-Type": "application/json"})
        self._meta_cache: dict[str, tuple[float, dict]] = {}

    async def close(self) -> None:
        await self._client.aclose()

    async def _post(self, body: dict, retries: int = 3):
        delay = 1.0
        for attempt in range(retries):
            try:
                r = await self._client.post(INFO_URL, json=body)
                if r.status_code == 429:
                    raise httpx.HTTPStatusError("rate limited", request=r.request, response=r)
                r.raise_for_status()
                return r.json()
            except (httpx.HTTPError, ValueError):
                if attempt == retries - 1:
                    raise
                await asyncio.sleep(delay)
                delay *= 2

    async def candles(self, coin: str, interval: str, bars: int) -> Candles:
        """Son `bars` mum (Hyperliquid tek istekte en fazla 5000 mum döndürür)."""
        now = int(time.time() * 1000)
        start = now - INTERVAL_MS[interval] * (bars + 2)
        raw = await self._post({"type": "candleSnapshot",
                                "req": {"coin": coin, "interval": interval, "startTime": start, "endTime": now}})
        raw = raw or []
        arr = lambda k: np.array([float(x[k]) for x in raw], dtype=float)  # noqa: E731
        t = np.array([int(x["t"]) for x in raw], dtype=np.int64)
        return Candles(t, arr("o"), arr("h"), arr("l"), arr("c"), arr("v"))

    async def asset_ctx(self, coin: str) -> AssetCtx | None:
        dex = coin.split(":")[0] if ":" in coin else ""
        cached = self._meta_cache.get(dex)
        if not cached or time.time() - cached[0] > 60:
            body = {"type": "metaAndAssetCtxs"}
            if dex:
                body["dex"] = dex
            meta, ctxs = await self._post(body)
            table = {}
            for u, c in zip(meta["universe"], ctxs):
                table[u["name"]] = (u, c)
            self._meta_cache[dex] = (time.time(), table)
            cached = self._meta_cache[dex]
        item = cached[1].get(coin)
        if not item:
            return None
        u, c = item
        f = lambda k: float(c.get(k) or 0.0)  # noqa: E731
        return AssetCtx(
            mark=f("markPx"), oracle=f("oraclePx"), funding=f("funding"),
            open_interest=f("openInterest"), prev_day=f("prevDayPx"), day_volume_usd=f("dayNtlVlm"),
            sz_decimals=int(u.get("szDecimals", 3)), max_leverage=int(u.get("maxLeverage", 10)),
        )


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
            from datetime import datetime
            ev = []
            for e in r.json():
                if e.get("impact") != "High" or e.get("country") not in ("USD",):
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
