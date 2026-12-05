"""Uzun vadeli trend takibi (zaman serisi momentumu) — günlük sinyal.

Kural (research/trend.py ile aynı): sinyal = ortalama(işaret(Kapanış − SMA_n)), n ∈ {20, 50, 100, 200};
long/nakit: maruziyet = max(sinyal, 0) × min(1,5; %20 / 30 günlük gerçekleşen oynaklık).
Test (maliyet dahil): BTC 2017–2026 Sharpe 1,39 · ETH 1,07 · Nasdaq 0,46 · Altın 0,51 (düşüşü ~yarıya indirir).
Veri: BTC/ETH Coinbase günlük (UTC), Nasdaq/Altın Yahoo günlük (NQ=F, GC=F).
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np

LOOKBACKS = (20, 50, 100, 200)
TARGET_VOL = 0.20
MAX_LEV = 1.5
PERIODS = {"BTC": 365, "ETH": 365, "GOLD": 252, "NASDAQ": 252}
ROLE = {"BTC": "alfa", "ETH": "alfa", "GOLD": "risk filtresi", "NASDAQ": "risk filtresi"}
BACKTEST = {"BTC": "Sharpe 1,39 · DD −12% (al-tut 0,74 · −37%)", "ETH": "Sharpe 1,07 · DD −18% (al-tut 0,65 · −43%)",
            "NASDAQ": "Sharpe 0,46 · DD −27% (al-tut 0,45 · −66%)", "GOLD": "Sharpe 0,51 · DD −33% (al-tut 0,65 · −48%)"}


@dataclass
class TrendState:
    market: str
    date: str
    close: float
    signal: float            # −1 … 1
    exposure: float          # long/nakit önerilen maruziyet (sermayenin oranı, ≤ 1,5)
    vol: float               # yıllık gerçekleşen oynaklık
    above: dict[int, bool]   # kapanış SMA_n üstünde mi
    smas: dict[int, float]

    @property
    def label(self) -> str:
        if self.signal >= 0.75:
            return "GÜÇLÜ YUKARI"
        if self.signal > 0:
            return "YUKARI (zayıf)"
        if self.signal == 0:
            return "NÖTR"
        if self.signal > -0.75:
            return "AŞAĞI (zayıf)"
        return "GÜÇLÜ AŞAĞI"


def compute(market: str, dates: list[str], closes: np.ndarray) -> TrendState | None:
    c = np.asarray(closes, dtype=float)
    if len(c) < max(LOOKBACKS) + 31:
        return None
    smas = {n: float(c[-n:].mean()) for n in LOOKBACKS}
    above = {n: bool(c[-1] > s) for n, s in smas.items()}
    sig = float(np.mean([np.sign(c[-1] - s) for s in smas.values()]))
    r = np.diff(c[-31:]) / c[-31:-1]
    vol = float(r.std(ddof=1) * np.sqrt(PERIODS[market]))
    lev = min(MAX_LEV, TARGET_VOL / vol) if vol > 0 else 0.0
    return TrendState(market, dates[-1], float(c[-1]), sig, max(sig, 0.0) * lev, vol, above, smas)


async def fetch_daily(md, market: str) -> tuple[list[str], np.ndarray]:
    """Kapanmış günlük mumlar (bugünkü oluşan mum hariç)."""
    if market in ("BTC", "ETH"):
        rows = []
        end = int(time.time())
        for _ in range(2):
            start = end - 300 * 86400
            d = await md.get(f"https://api.exchange.coinbase.com/products/{market}-USD/candles",
                             {"granularity": 86400,
                              "start": datetime.fromtimestamp(start, timezone.utc).isoformat(),
                              "end": datetime.fromtimestamp(end, timezone.utc).isoformat()}, venue="coinbase")
            rows += [(int(x[0]), float(x[4])) for x in d]
            end = start
        rows = sorted(dict(rows).items())
        today = int(time.time()) // 86400 * 86400
        rows = [(t, c) for t, c in rows if t < today]
    else:
        sym = {"GOLD": "GC=F", "NASDAQ": "NQ=F"}[market]
        j = await md.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
                         {"interval": "1d", "range": "2y"}, venue="yahoo")
        res = j["chart"]["result"][0]
        cl = res["indicators"]["quote"][0]["close"]
        rows = [(int(t), float(v)) for t, v in zip(res["timestamp"], cl) if v is not None]
        last_trade = res.get("meta", {}).get("regularMarketTime")
        # seans sürüyorsa son günlük mum henüz kapanmamıştır
        if rows and last_trade and time.time() - last_trade < 3600:
            rows = rows[:-1]
    dates = [datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d") for t, _ in rows]
    return dates, np.array([c for _, c in rows])
