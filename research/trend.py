"""Uzun vadeli trend takibi (zaman serisi momentumu) — günlük veri, önceden sabitlenmiş kurallar.

Kural (literatürdeki standart; bizim tarafımızdan ayar yok):
  sinyal = ortalama( işaret(Kapanış − SMA_n) ), n ∈ {20, 50, 100, 200}   → {−1, −0,5, 0, 0,5, 1}
  Varyant L/F (long/nakit): pozisyon = max(sinyal, 0)    Varyant L/S: pozisyon = sinyal
  Boyut: hedef oynaklık %20 / gerçekleşen 30 günlük oynaklık (en fazla 1,5×)
  Pozisyon kapanıştaki bilgiyle belirlenir, ERTESİ günün getirisine uygulanır.
  Maliyet: değişen pozisyon başına kripto %0,05, Nasdaq/altın %0,02.
Kaynaklar: Moskowitz, Ooi, Pedersen (2012) "Time Series Momentum"; Hurst, Ooi, Pedersen (2017)
"A Century of Evidence on Trend-Following"; Liu & Tsyvinski (2021) "Risks and Returns of Cryptocurrency".
Çalıştırma: python -m research.trend
"""
from __future__ import annotations

import pathlib
import time

import httpx
import numpy as np
import pandas as pd

from .data import CACHE, H

LOOKBACKS = (20, 50, 100, 200)
TARGET_VOL = 0.20
MAX_LEV = 1.5
COST = {"BTC": 0.0005, "ETH": 0.0005, "GOLD": 0.0002, "NASDAQ": 0.0002}
PERIODS = {"BTC": 365, "ETH": 365, "GOLD": 252, "NASDAQ": 252}


def daily(key: str, refresh: bool = False) -> pd.Series:
    CACHE.mkdir(exist_ok=True)
    f = CACHE / f"daily_{key}.pkl"
    if f.exists() and not refresh:
        return pd.read_pickle(f)
    with httpx.Client(timeout=30, headers=H) as c:
        if key in ("BTC", "ETH"):
            rows, start = [], 0
            while True:
                d = c.get("https://data-api.binance.vision/api/v3/klines",
                          params={"symbol": f"{key}USDT", "interval": "1d", "startTime": start, "limit": 1000}).json()
                rows += [(x[0], float(x[4])) for x in d]
                if len(d) < 1000:
                    break
                start = d[-1][0] + 86_400_000
            s = pd.Series({pd.Timestamp(t, unit="ms", tz="UTC"): v for t, v in rows})
        else:
            sym = {"GOLD": "GC=F", "NASDAQ": "NQ=F"}[key]
            j = c.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
                      params={"interval": "1d", "period1": 0, "period2": int(time.time())}).json()["chart"]["result"][0]
            cl = j["indicators"]["quote"][0]["close"]
            s = pd.Series({pd.Timestamp(t, unit="s", tz="UTC").normalize(): v for t, v in zip(j["timestamp"], cl)
                           if v is not None})
    s = s[~s.index.duplicated(keep="last")].sort_index()
    s.to_pickle(f)
    return s


def signal(close: pd.Series) -> pd.Series:
    return pd.concat([np.sign(close - close.rolling(n).mean()) for n in LOOKBACKS], axis=1).mean(axis=1)


def position(close: pd.Series, per: int, long_only: bool) -> pd.Series:
    sig = signal(close)
    if long_only:
        sig = sig.clip(lower=0)
    vol = close.pct_change().rolling(30).std() * np.sqrt(per)
    lev = (TARGET_VOL / vol).clip(upper=MAX_LEV)
    return (sig * lev).dropna()


def backtest(close: pd.Series, key: str, long_only: bool) -> pd.Series:
    per = PERIODS[key]
    pos = position(close, per, long_only)
    ret = close.pct_change().reindex(pos.index)
    gross = pos.shift(1) * ret
    turnover = pos.diff().abs().fillna(pos.abs())
    return (gross - turnover * COST[key]).dropna()


def metrics(r: pd.Series, per: int) -> dict:
    if len(r) < 30 or r.std() == 0:
        return {}
    eq = (1 + r).cumprod()
    years = len(r) / per
    return {"cagr": eq.iloc[-1] ** (1 / years) - 1, "sharpe": r.mean() / r.std() * np.sqrt(per),
            "dd": float((eq / eq.cummax() - 1).min()), "vol": r.std() * np.sqrt(per)}


def fmt(m: dict) -> str:
    if not m:
        return "—"
    return f"{m['cagr'] * 100:+.1f}% · Sharpe {m['sharpe']:.2f} · DD {m['dd'] * 100:.0f}%"


def main() -> None:
    rows = ["# Uzun vadeli trend takibi — günlük, maliyet dahil", "",
            "Kural: 20/50/100/200 günlük ortalamaların işaret ortalaması, %20 hedef oynaklık. "
            "Dönemler = verinin üç eşit parçası (tutarlılık).", "",
            "| Piyasa · varyant | Dönem | Tümü | 1. üçte bir | 2. üçte bir | 3. üçte bir | Al-tut (aynı oynaklık) |",
            "|---|---|---|---|---|---|---|"]
    for key in ("BTC", "ETH", "GOLD", "NASDAQ"):
        close = daily(key, refresh=True)
        per = PERIODS[key]
        for lo in (True, False):
            r = backtest(close, key, lo)
            n = len(r) // 3
            parts = [r.iloc[:n], r.iloc[n:2 * n], r.iloc[2 * n:]]
            bh = close.pct_change().reindex(r.index)
            bh = bh * (TARGET_VOL / (bh.std() * np.sqrt(per)))
            rows.append(f"| {key} · {'long/nakit' if lo else 'long/short'} | {r.index[0]:%Y}–{r.index[-1]:%Y} | "
                        f"{fmt(metrics(r, per))} | " + " | ".join(fmt(metrics(p, per)) for p in parts)
                        + f" | {fmt(metrics(bh, per))} |")
            print(rows[-1], flush=True)
    out = pathlib.Path(__file__).parent / "TREND.md"
    out.write_text("\n".join(rows) + "\n")
    print("yazıldı:", out)


if __name__ == "__main__":
    main()
