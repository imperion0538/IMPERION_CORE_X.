"""Veri katmanı — çok borsalı uzlaşı (konsensüs) mumları.

Her piyasa için birden çok borsadan (spot + vadeli) mum çekilir, aynı zaman damgasında birleştirilir:
- Fiyat seviyesi referans kaynağa (listedeki ilk kaynak) göre baz farkı düzeltilir.
- OHLC = kaynakların medyanı; o mumda hacmi 0 olan (bayat) kaynak ve medyandan %0,6'dan fazla sapan
  kaynak atılır. 3'ten az kaynak olan mumda fiyat referans kaynaktan alınır (diğerleri yedek).
- Hacim = her kaynağın kendi tipik hacmine göre normalize edilmiş göreli hacimlerin ortalaması.
Nasdaq ve Altın'da yalnız CME Globex saatlerindeki mumlar kullanılır (hafta sonu / günlük ara atılır).
4 saatlik mumlar 1 saatlikten üretilir. Erişilemeyen kaynak (ülke engeli vb.) otomatik atlanır.
"""
from __future__ import annotations

import asyncio
import warnings
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx
import numpy as np

from .config import MARKETS, Feed, Market
from .venues import FETCHERS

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


ET = ZoneInfo("America/New_York")
OUTLIER_TOL = 0.006


def cme_open(ts_ms: int) -> bool:
    """CME Globex (endeks + metal): Paz 18:00 – Cum 17:00 New York, her gün 17:00–18:00 ara."""
    d = datetime.fromtimestamp(ts_ms / 1000, ET)
    wd, h = d.weekday(), d.hour
    if wd == 5:
        return False
    if wd == 6:
        return h >= 18
    if wd == 4:
        return h < 17
    return h != 17


def _empty() -> Candles:
    return _from_rows([])


def combine(series: list[tuple[str, Candles]], tol: float = OUTLIER_TOL) -> tuple[Candles, dict[str, dict]]:
    """Kaynakları tek uzlaşı serisinde birleştir. series[0] fiyat seviyesi referansıdır."""
    series = [(n, cd) for n, cd in series if len(cd)]
    if not series:
        return _empty(), {}
    T = np.unique(np.concatenate([cd.t for _, cd in series]))
    k, n = len(series), len(T)
    O, H, L, C = (np.full((k, n), np.nan) for _ in range(4))
    V = np.zeros((k, n))
    for j, (_, cd) in enumerate(series):
        idx = np.searchsorted(T, cd.t)
        ok = np.logical_and.reduce([np.isfinite(a) & (a > 0) for a in (cd.o, cd.h, cd.l, cd.c, cd.v)])
        O[j, idx[ok]], H[j, idx[ok]], L[j, idx[ok]], C[j, idx[ok]] = cd.o[ok], cd.h[ok], cd.l[ok], cd.c[ok]
        V[j, idx[ok]] = cd.v[ok]
    info: dict[str, dict] = {}
    # baz farkı: referansla son 500 ortak mumdaki oranın medyanı
    for j, (name, _) in enumerate(series):
        scale = 1.0
        if j:
            both = np.where(np.isfinite(C[0]) & np.isfinite(C[j]))[0][-500:]
            if len(both) >= 20:
                scale = float(np.median(C[0, both] / C[j, both]))
        for M in (O, H, L, C):
            M[j] *= scale
        info[name] = {"scale": scale}
    present = np.isfinite(C)
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(C, axis=0)
        # en az 3 kaynak varsa medyandan sapan kaynak atılır
        bad = present & (np.abs(C / med - 1) > tol) & (present.sum(axis=0) >= 3)
    # 3'ten az kaynak varsa çoğunluk oluşmaz: referans kaynak varsa fiyat ondan alınır, diğerleri yedektir
    few = (present.sum(axis=0) < 3) & present[0]
    bad[1:, few] = True
    for M in (O, H, L, C):
        M[bad] = np.nan
    V[bad] = 0
    present = np.isfinite(C)
    keep = present.any(axis=0)
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        o, h, l, c = (np.nanmedian(M[:, keep], axis=0) for M in (O, H, L, C))
        typ = np.array([np.median(V[j][V[j] > 0]) if (V[j] > 0).any() else 1.0 for j in range(k)])
        rel = (V / typ[:, None])[:, keep]
        v = rel.sum(axis=0) / np.maximum(present[:, keep].sum(axis=0), 1)
    h = np.maximum.reduce([h, o, c])
    l = np.minimum.reduce([l, o, c])
    out = Candles(T[keep].astype(np.int64), o, h, l, c, v)
    for j, (name, cd) in enumerate(series):
        info[name].update(bars=int(len(cd)), last_t=int(cd.t[-1]), last_c=float(cd.c[-1]),
                          dropped=int(bad[j].sum()), used=present[j, keep])
    return out, info


@dataclass
class FeedStatus:
    name: str
    venue: str
    kind: str
    backup: bool
    ok: bool = False
    error: str | None = None
    bars: int = 0
    last_t: int | None = None
    last_c: float | None = None
    basis_pct: float = 0.0
    in_last_bar: bool = False


class MarketData:
    """Tüm piyasalar için uzlaşı mumu sağlayıcı. Kaynak başına artımlı önbellek tutar."""

    TTL = 50.0

    def __init__(self, timeout: float = 20.0):
        self._client = httpx.AsyncClient(timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (imperion-quantum)"})
        self._sem: dict[str, asyncio.Semaphore] = {}
        self._feed_cache: dict[tuple, tuple[float, int, Candles]] = {}
        self._resolved: dict[tuple, tuple[float, str]] = {}
        self._cache: dict[tuple, tuple[float, Candles]] = {}
        self.status: dict[str, list[FeedStatus]] = {}

    @property
    def http(self) -> httpx.AsyncClient:
        return self._client

    async def close(self) -> None:
        await self._client.aclose()

    def _venue_sem(self, venue: str) -> asyncio.Semaphore:
        if venue not in self._sem:
            self._sem[venue] = asyncio.Semaphore(2 if venue == "okx" else 4)
        return self._sem[venue]

    async def _request(self, method: str, url: str, venue: str, retries: int, **kw):
        delay = 1.0
        for attempt in range(retries):
            try:
                async with self._venue_sem(venue):
                    r = await self._client.request(method, url, **kw)
                if r.status_code == 429:
                    raise httpx.HTTPStatusError("rate limited", request=r.request, response=r)
                if r.status_code in (403, 451):  # ülke engeli: tekrar denemenin anlamı yok
                    raise RuntimeError(f"erişim engelli (HTTP {r.status_code})")
                r.raise_for_status()
                return r.json()
            except (httpx.HTTPError, ValueError):
                if attempt >= retries - 1:
                    raise
                await asyncio.sleep(delay)
                delay *= 2

    async def get(self, url: str, params: dict, venue: str = "", retries: int = 3):
        return await self._request("GET", url, venue, retries, params=params)

    async def post(self, url: str, body: dict, venue: str = "", retries: int = 3):
        return await self._request("POST", url, venue, retries, json=body)

    async def resolve(self, ns: str, key: str, fn) -> str:
        hit = self._resolved.get((ns, key))
        if hit and time.time() - hit[0] < 6 * 3600:
            return hit[1]
        val = await fn(self, key)
        self._resolved[(ns, key)] = (time.time(), val)
        return val

    async def feed_candles(self, feed: Feed, interval: str, bars: int) -> Candles:
        """Tek kaynağın mumları; ilk çağrıda derin geçmiş, sonra yalnız son mumlar çekilir."""
        step = INTERVAL_MS[interval]
        key = (feed, interval)
        now_ms = int(time.time() * 1000)
        hit = self._feed_cache.get(key)
        if hit and hit[1] >= bars and time.time() - hit[0] < self.TTL:
            return hit[2]
        fetch = FETCHERS[(feed.venue, feed.kind)]
        if hit and hit[1] >= bars and len(hit[2]):
            since = int(hit[2].t[-1]) - 3 * step
            new = await fetch(self, feed, interval, since)
            old = hit[2]
            rows = list(zip(old.t.tolist(), old.o, old.h, old.l, old.c, old.v)) + new
            cd = _from_rows(rows)
            cd = cd.tail(int(bars * 1.2) + 10) if len(cd) > bars * 1.2 + 10 else cd
            depth = hit[1]
        else:
            cd = _from_rows(await fetch(self, feed, interval, now_ms - (bars + 2) * step))
            depth = bars
        self._feed_cache[key] = (time.time(), depth, cd)
        return cd

    async def candles(self, market: str | Market, interval: str, bars: int) -> Candles:
        mk = market if isinstance(market, Market) else MARKETS[market]
        base_iv = "1h" if interval == "4h" else interval
        base_bars = bars * 4 + 8 if interval == "4h" else bars
        if mk.hours == "cme":  # kapalı saatler atılacağı için fazladan geçmiş
            base_bars = int(base_bars * 1.45) + 20
        key = (mk.key, base_iv, base_bars)
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < self.TTL:
            cd = hit[1]
        else:
            cd = await self._build(mk, base_iv, base_bars)
            self._cache[key] = (time.time(), cd)
        if interval == "4h":
            cd = resample(cd, "4h")
        return cd.tail(bars) if len(cd) > bars else cd

    async def _build(self, mk: Market, interval: str, bars: int) -> Candles:
        step = INTERVAL_MS[interval]
        sts = {f: FeedStatus(f.name, f.venue, f.kind, f.backup) for f in mk.feeds}

        async def load(feeds: list[Feed]) -> list[tuple[Feed, Candles]]:
            res = await asyncio.gather(*(self.feed_candles(f, interval, bars) for f in feeds),
                                       return_exceptions=True)
            out = []
            for f, r in zip(feeds, res):
                if isinstance(r, Exception):
                    sts[f].error = (str(r) or type(r).__name__)[:120]
                elif not len(r):
                    sts[f].error = "veri yok"
                else:
                    out.append((f, r))
            return out

        got = await load([f for f in mk.feeds if not f.backup])
        if mk.hours == "cme":
            got = [(f, _filter(cd, cme_open)) for f, cd in got]
        cd, info = combine([(f.name, c) for f, c in got])
        if not len(cd):
            backup = await load([f for f in mk.feeds if f.backup])
            if mk.hours == "cme":
                backup = [(f, _filter(c, cme_open)) for f, c in backup]
            cd, backup_info = combine([(f.name, c) for f, c in backup])
            got += backup
            info.update(backup_info)
        now_ms = int(time.time() * 1000)
        last_closed = int(np.searchsorted(cd.t, now_ms - step, side="right")) - 1 if len(cd) else -1
        for f, _ in got:
            i = info.get(f.name)
            if not i or not i["used"].any():
                sts[f].error = "geçerli mum yok"
                continue
            s = sts[f]
            s.ok, s.bars, s.last_t, s.last_c = True, i["bars"], i["last_t"], i["last_c"]
            s.basis_pct = (1 / i["scale"] - 1) * 100
            s.in_last_bar = bool(last_closed >= 0 and i["used"][last_closed])
        if interval == "15m" or mk.key not in self.status:
            self.status[mk.key] = list(sts.values())
        return cd


def _filter(cd: Candles, pred) -> Candles:
    m = np.array([pred(int(t)) for t in cd.t], dtype=bool)
    return Candles(cd.t[m], cd.o[m], cd.h[m], cd.l[m], cd.c[m], cd.v[m])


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
