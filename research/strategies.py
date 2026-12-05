"""Strateji aileleri + ortak işlem simülatörü.

Varsayımlar (temkinli):
- Aynı mumda hem stop hem hedef görülürse STOP sayılır.
- Bekleyen emirle (kırılım) girişte, giriş mumu stop seviyesine de değdiyse STOP sayılır.
- Maliyet her yön için fiyatın COST oranı kadar (komisyon + kayma), R'den düşülür.
- Tüm sinyaller yalnız kapanmış mum / geçmiş bilgisiyle üretilir (ileriye bakma yok).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

COST = {"BTC": 0.0005, "ETH": 0.0005, "GOLD": 0.0002, "NASDAQ": 0.0002}
TZ = {"LON": ("Europe/London", 8, 0, 16, 30), "NY": ("America/New_York", 9, 30, 16, 0)}


@dataclass
class Trade:
    market: str
    t: pd.Timestamp
    d: int
    r: float


@dataclass
class Bars:
    key: str
    df: pd.DataFrame
    step_min: int
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    v: np.ndarray
    atr: np.ndarray
    utc_hour: np.ndarray

    @classmethod
    def of(cls, key: str, df: pd.DataFrame) -> "Bars":
        step = int(pd.Series(df.index).diff().dt.total_seconds().div(60).mode()[0])
        h, l, c = df["h"].values, df["l"].values, df["c"].values
        pc = np.r_[c[0], c[:-1]]
        tr = np.maximum.reduce([h - l, np.abs(h - pc), np.abs(l - pc)])
        atr = pd.Series(tr).ewm(alpha=1 / 14, adjust=False).mean().values
        return cls(key, df, step, df["o"].values, h, l, c, df["v"].values, atr,
                   df.index.hour.values + df.index.minute.values / 60)

    def bars_for(self, minutes: float) -> int:
        return max(1, int(round(minutes / self.step_min)))


def simulate(b: Bars, start: int, entry: float, stop: float, d: int, target_r: float | None, end: int,
             check_entry_bar: bool = False) -> float | None:
    """start: hedef/stop kontrolünün başladığı mum. end: zaman çıkışı mumu (kapanışta çıkılır)."""
    risk = abs(entry - stop)
    if risk <= 0 or end <= start - 1 or end >= len(b.c):
        return None
    cost_r = 2 * COST[b.key] * entry / risk
    if check_entry_bar:
        j = start - 1
        if (d == 1 and b.l[j] <= stop) or (d == -1 and b.h[j] >= stop):
            return -1 - cost_r
    tgt = entry + d * target_r * risk if target_r else None
    for j in range(start, end + 1):
        if d == 1:
            if b.l[j] <= stop:
                return -1 - cost_r
            if tgt is not None and b.h[j] >= tgt:
                return target_r - cost_r
        else:
            if b.h[j] >= stop:
                return -1 - cost_r
            if tgt is not None and b.l[j] <= tgt:
                return target_r - cost_r
    return d * (b.c[end] - entry) / risk - cost_r


def _local(b: Bars, sess: str) -> tuple[pd.DatetimeIndex, int, int]:
    tz, oh, om, ch, cm = TZ[sess]
    return b.df.index.tz_convert(tz), oh * 60 + om, ch * 60 + cm


# ------------------------------------------------------------------ A) Açılış aralığı kırılımı
def orb(b: Bars, session: str, range_min: int, target: float | None, entry_window_min: int = 180) -> list[Trade]:
    loc, open_m, close_m = _local(b, session)
    mins = loc.hour * 60 + loc.minute
    # 1 saatlik veride açılış ızgaraya oturmuyorsa açılışı içeren mumdan başla
    open_m = open_m - open_m % b.step_min
    rng_n = b.bars_for(max(range_min, b.step_min))
    dates = loc.normalize()
    out: list[Trade] = []
    starts = np.where(mins == open_m)[0]
    for s in starts:
        e = s + rng_n
        if e >= len(b.c) or dates[e - 1] != dates[s]:
            continue
        if (b.df.index[e - 1] - b.df.index[s]).total_seconds() / 60 > (rng_n - 1) * b.step_min:
            continue  # aralıkta eksik mum
        hi, lo = b.h[s:e].max(), b.l[s:e].min()
        last_entry = open_m + range_min + entry_window_min
        close_idx = e
        while close_idx + 1 < len(b.c) and dates[close_idx + 1] == dates[s] and mins[close_idx + 1] < close_m:
            close_idx += 1
        for j in range(e, close_idx + 1):
            if mins[j] >= last_entry:
                break
            up, dn = b.h[j] > hi, b.l[j] < lo
            if up and dn:
                break
            if up or dn:
                d = 1 if up else -1
                entry, stop = (hi, lo) if up else (lo, hi)
                r = simulate(b, j + 1, entry, stop, d, target, close_idx, check_entry_bar=True)
                if r is not None:
                    out.append(Trade(b.key, b.df.index[j], d, r))
                break
    return out


# ------------------------------------------------------------------ B) Likidite süpürme + dönüş
def _day_key(b: Bars, cme: bool) -> pd.Index:
    idx = b.df.index
    return (idx.tz_convert("America/New_York") + pd.Timedelta(hours=6)).normalize() if cme else idx.normalize()


def sweep(b: Bars, levels: str, target: float, cme: bool, hold_h: float = 4) -> list[Trade]:
    day = _day_key(b, cme)
    df = pd.DataFrame({"h": b.h, "l": b.l, "day": day}, index=b.df.index)
    g = df.groupby("day").agg(h=("h", "max"), l=("l", "min"))
    prev = g.shift(1)
    pdh = prev["h"].reindex(day).values
    pdl = prev["l"].reindex(day).values
    uh = b.utc_hour
    utc_day = b.df.index.normalize()
    asia = df[(uh < 7)].groupby(utc_day[uh < 7]).agg(h=("h", "max"), l=("l", "min"))
    ah = asia["h"].reindex(utc_day).values
    al = asia["l"].reindex(utc_day).values
    lv_hi, lv_lo = [], []
    if levels in ("PD", "BOTH"):
        lv_hi.append(pdh)
        lv_lo.append(pdl)
    if levels in ("ASIA", "BOTH"):
        lv_hi.append(ah)
        lv_lo.append(al)
    hold = b.bars_for(hold_h * 60)
    used: set = set()
    out: list[Trade] = []
    busy_until = -1
    for i in range(1, len(b.c) - 1):
        if not (7 <= uh[i] < 20) or i <= busy_until:
            continue
        a = b.atr[i - 1]
        sig = None
        for k, (H, L) in enumerate(zip(lv_hi, lv_lo)):
            hi, lo = H[i], L[i]
            if np.isfinite(hi) and b.h[i] > hi and b.c[i] < hi and (k, "S", utc_day[i]) not in used:
                sig = (-1, b.h[i] + 0.1 * a, (k, "S", utc_day[i]))
                break
            if np.isfinite(lo) and b.l[i] < lo and b.c[i] > lo and (k, "L", utc_day[i]) not in used:
                sig = (1, b.l[i] - 0.1 * a, (k, "L", utc_day[i]))
                break
        if not sig:
            continue
        d, stop, key = sig
        used.add(key)
        entry = b.c[i]
        if abs(entry - stop) < 0.3 * a:
            stop = entry - d * 0.3 * a
        end = min(i + hold, len(b.c) - 1)
        r = simulate(b, i + 1, entry, stop, d, target, end)
        if r is not None:
            out.append(Trade(b.key, b.df.index[i], d, r))
            busy_until = end
    return out


# ------------------------------------------------------------------ C) Trendde VWAP geri çekilmesi
def vwap_pullback(b: Bars, ema_h: int, target: float, cme: bool, hold_h: float = 8) -> list[Trade]:
    day = _day_key(b, cme)
    tp = (b.h + b.l + b.c) / 3
    vol = np.where(b.v > 0, b.v, 1e-9)
    s = pd.DataFrame({"pv": tp * vol, "v": vol, "day": day})
    vwap = (s.groupby("day")["pv"].cumsum() / s.groupby("day")["v"].cumsum()).values
    hourly = b.df["c"].resample("1h").last().dropna()
    ema = hourly.ewm(span=ema_h, adjust=False).mean()
    slope = ema - ema.shift(4)
    # yalnız kapanmış saatlik değer: bir saat kaydır
    ema_b = ema.shift(1).reindex(b.df.index, method="ffill").values
    slope_b = slope.shift(1).reindex(b.df.index, method="ffill").values
    hold = b.bars_for(hold_h * 60)
    out: list[Trade] = []
    busy_until = -1
    uh = b.utc_hour
    for i in range(3, len(b.c) - 1):
        if i <= busy_until or not (7 <= uh[i] < 20) or not np.isfinite(ema_b[i]):
            continue
        up = b.c[i] > ema_b[i] and slope_b[i] > 0
        dn = b.c[i] < ema_b[i] and slope_b[i] < 0
        d = 0
        if up and b.c[i - 1] > vwap[i - 1] and b.l[i] <= vwap[i] < b.c[i]:
            d = 1
        elif dn and b.c[i - 1] < vwap[i - 1] and b.h[i] >= vwap[i] > b.c[i]:
            d = -1
        if not d:
            continue
        a = b.atr[i - 1]
        entry = b.c[i]
        stop = (b.l[i - 2:i + 1].min() - 0.1 * a) if d == 1 else (b.h[i - 2:i + 1].max() + 0.1 * a)
        if abs(entry - stop) < 0.5 * a:
            stop = entry - d * 0.5 * a
        end = min(i + hold, len(b.c) - 1)
        r = simulate(b, i + 1, entry, stop, d, target, end)
        if r is not None:
            out.append(Trade(b.key, b.df.index[i], d, r))
            busy_until = end
    return out


# ------------------------------------------------------------------ D) Fonlama aşırılığı (ters yön, kripto)
def funding_contra(b: Bars, fund: pd.Series, q: float, session: str, target: float | None,
                   hold_h: float = 24) -> list[Trade]:
    f24 = fund.rolling(24).mean()
    rank = f24.rolling(720, min_periods=240).rank(pct=True)
    rank_b = rank.shift(1).reindex(b.df.index, method="ffill").values  # yalnız kapanmış saat
    hourly = b.df.resample("1h").agg({"h": "max", "l": "min", "c": "last"}).dropna()
    pc = hourly["c"].shift(1)
    tr = pd.concat([hourly["h"] - hourly["l"], (hourly["h"] - pc).abs(), (hourly["l"] - pc).abs()], axis=1).max(axis=1)
    atr_h = tr.ewm(alpha=1 / 14, adjust=False).mean().shift(1).reindex(b.df.index, method="ffill").values
    loc, open_m, _ = _local(b, session)
    mins = loc.hour * 60 + loc.minute
    hold = b.bars_for(hold_h * 60)
    out: list[Trade] = []
    busy_until = -1
    for i in np.where(mins == open_m)[0]:
        if i <= busy_until or i + 1 >= len(b.c) or not np.isfinite(rank_b[i]) or not np.isfinite(atr_h[i]):
            continue
        d = -1 if rank_b[i] >= q else 1 if rank_b[i] <= 1 - q else 0
        if not d:
            continue
        entry = b.c[i]
        stop = entry - d * 1.5 * atr_h[i]
        end = min(i + hold, len(b.c) - 1)
        r = simulate(b, i + 1, entry, stop, d, target, end)
        if r is not None:
            out.append(Trade(b.key, b.df.index[i], d, r))
            busy_until = end
    return out
