"""Gün içi deneme sinyalleri — araştırmada (research/run.py) seçilen kurallar, birebir.

1) Londra açılış kırılımı (yalnız BTC):
   Aralık = 08:00–08:15 Londra mumunun yüksek/düşüğü. 08:15–11:15 arasında ilk kırılım işlem açar:
   yükseği aşarsa LONG (giriş = aralık yükseği, stop = aralık düşüğü), düşüğü kırarsa SHORT (tersi).
   Hedef yok; stop olmazsa 16:30 Londra'da kapat. Aynı mumda iki yön kırılırsa o gün işlem yok.
   Test: BTC son test +0,48R/işlem (maliyet 0), +0,34R (%0,01/yön); ETH negatif olduğu için dışarıda.
2) Fonlama aşırılığı, ters yön (BTC, ETH — Hyperliquid fonlaması):
   24 saatlik ortalama fonlamanın son 30 gündeki yüzdelik sırası ≥ %95 → SHORT, ≤ %5 → LONG.
   Karar 09:30 NY mumunun kapanışında; stop 1,5 × saatlik ATR(14), hedef 2R, en fazla 24 saat.
   Doğrulama: n=44, +0,46R (%0,01/yön) — örnek küçük, kanıt değil.
Kripto 7/24 işlem gördüğü için (araştırmadaki gibi) hafta sonu da çalışır.
Hiçbir yerde emir gönderilmez; yalnız sinyal üretilir ve sanal sonuç kaydedilir.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np

from .data import Candles

LON = ZoneInfo("Europe/London")
NY = ZoneInfo("America/New_York")
BAR_MS = 15 * 60_000

ORB_MARKETS = ("BTC",)
ORB_OPEN, ORB_RANGE, ORB_WINDOW, ORB_CLOSE = 8 * 60, 15, 180, 16 * 60 + 30

FUND_MARKETS = ("BTC", "ETH")
FUND_Q, FUND_STOP_ATR, FUND_TARGET_R, FUND_HOLD_MS = 0.95, 1.5, 2.0, 24 * 3_600_000
FUND_DECISION_M = 9 * 60 + 30


# ------------------------------------------------------------------ Londra açılış kırılımı
@dataclass
class OrbDay:
    market: str
    date: str
    status: str                 # bekliyor | emir | aktif | stop | kapandi | iptal | pencere
    hi: float | None = None
    lo: float | None = None
    direction: int = 0
    entry: float | None = None
    stop: float | None = None
    exit: float | None = None
    r: float | None = None      # brüt R
    entry_ms: int | None = None
    range_end_ms: int | None = None
    window_end_ms: int | None = None
    close_ms: int | None = None


def _lon_minutes(t_ms: int) -> tuple[str, int]:
    d = datetime.fromtimestamp(t_ms / 1000, LON)
    return d.strftime("%Y-%m-%d"), d.hour * 60 + d.minute


def orb_evaluate(market: str, cd: Candles, now_ms: int) -> OrbDay:
    """Bugünün Londra kırılım durumunu yalnız kapanmış 15 dk mumlarla yeniden oynat."""
    today, _ = _lon_minutes(now_ms)
    day0 = datetime.strptime(today, "%Y-%m-%d").replace(tzinfo=LON)
    at = lambda m: int(day0.replace(hour=m // 60, minute=m % 60).timestamp() * 1000)  # noqa: E731
    st = OrbDay(market, today, "bekliyor", range_end_ms=at(ORB_OPEN + ORB_RANGE),
                window_end_ms=at(ORB_OPEN + ORB_RANGE + ORB_WINDOW), close_ms=at(ORB_CLOSE))
    closed = cd.t + BAR_MS <= now_ms
    idx = [i for i in np.where(closed)[0] if _lon_minutes(int(cd.t[i]))[0] == today]
    rng = [i for i in idx if ORB_OPEN <= _lon_minutes(int(cd.t[i]))[1] < ORB_OPEN + ORB_RANGE]
    if len(rng) * 15 < ORB_RANGE:
        return st
    st.hi, st.lo = float(cd.h[rng].max()), float(cd.l[rng].min())
    st.status = "emir"
    after = [i for i in idx if _lon_minutes(int(cd.t[i]))[1] >= ORB_OPEN + ORB_RANGE
             and _lon_minutes(int(cd.t[i]))[1] < ORB_CLOSE]
    j_hit = None
    for i in after:
        if _lon_minutes(int(cd.t[i]))[1] >= ORB_OPEN + ORB_RANGE + ORB_WINDOW:
            break
        up, dn = cd.h[i] > st.hi, cd.l[i] < st.lo
        if up and dn:
            st.status = "iptal"
            return st
        if up or dn:
            j_hit = i
            st.direction = 1 if up else -1
            break
    if j_hit is None:
        if now_ms >= st.window_end_ms:
            st.status = "pencere"
        return st
    d = st.direction
    st.entry, st.stop = (st.hi, st.lo) if d == 1 else (st.lo, st.hi)
    st.entry_ms = int(cd.t[j_hit])
    risk = abs(st.entry - st.stop)
    st.status = "aktif"
    # giriş mumu stopa da değdiyse stop (araştırmadaki temkinli varsayım)
    if (d == 1 and cd.l[j_hit] <= st.stop) or (d == -1 and cd.h[j_hit] >= st.stop):
        st.status, st.exit, st.r = "stop", st.stop, -1.0
        return st
    for i in after:
        if i <= j_hit:
            continue
        if (d == 1 and cd.l[i] <= st.stop) or (d == -1 and cd.h[i] >= st.stop):
            st.status, st.exit, st.r = "stop", st.stop, -1.0
            return st
    if after and int(cd.t[after[-1]]) + BAR_MS >= st.close_ms:
        st.exit = float(cd.c[after[-1]])
        st.status, st.r = "kapandi", d * (st.exit - st.entry) / risk
    return st


# ------------------------------------------------------------------ fonlama aşırılığı
def funding_rank(hours_ms: np.ndarray, rates: np.ndarray, as_of_ms: int) -> float | None:
    """as_of anından en az 1 saat önce biten saatlere kadar: 24s ortalama fonlamanın 30 günlük yüzdelik sırası."""
    m = hours_ms <= (as_of_ms // 3_600_000) * 3_600_000 - 3_600_000
    r = rates[m]
    if len(r) < 24 + 240:
        return None
    f24 = np.convolve(r, np.ones(24) / 24, mode="valid")
    win = f24[-720:]
    x = win[-1]
    # pandas rank(pct=True, method="average") ile aynı
    return float(((win < x).sum() + ((win == x).sum() + 1) / 2) / len(win))


def hourly_atr(cd: Candles, as_of_ms: int) -> float | None:
    """as_of'tan önce tamamlanan saatlik mumlarla ATR(14) (Wilder/EMA)."""
    cutoff = (as_of_ms // 3_600_000) * 3_600_000
    hrs = cd.t // 3_600_000
    keys = np.unique(hrs[cd.t + BAR_MS <= cutoff])
    if len(keys) < 30:
        return None
    hh = np.array([cd.h[hrs == k].max() for k in keys])
    ll = np.array([cd.l[hrs == k].min() for k in keys])
    cc = np.array([cd.c[hrs == k][-1] for k in keys])
    pc = np.r_[cc[0], cc[:-1]]
    tr = np.maximum.reduce([hh - ll, np.abs(hh - pc), np.abs(ll - pc)])
    tr[0] = hh[0] - ll[0]
    a = tr[0]
    for v in tr[1:]:
        a += (v - a) / 14
    return float(a)


def funding_decision_bar(cd: Candles, now_ms: int) -> int | None:
    """Bugünün 09:30 NY mumu kapandıysa indeksi."""
    today = datetime.fromtimestamp(now_ms / 1000, NY)  # kripto 7/24: araştırmada hafta sonu da dahil
    t0 = int(today.replace(hour=9, minute=30, second=0, microsecond=0).timestamp() * 1000)
    hit = np.where(cd.t == t0)[0]
    if not len(hit) or t0 + BAR_MS > now_ms:
        return None
    return int(hit[0])


def funding_signal(cd: Candles, i: int, hours_ms: np.ndarray, rates: np.ndarray) -> dict | None:
    t = int(cd.t[i])
    rank = funding_rank(hours_ms, rates, t)
    atr = hourly_atr(cd, t)
    if rank is None or not atr:
        return None
    d = -1 if rank >= FUND_Q else 1 if rank <= 1 - FUND_Q else 0
    sig = {"rank": rank, "atr": atr, "direction": d, "bar_ms": t}
    if d:
        entry = float(cd.c[i])
        stop = entry - d * FUND_STOP_ATR * atr
        sig.update(entry=entry, stop=stop, target=entry + d * FUND_TARGET_R * abs(entry - stop),
                   end_ms=t + BAR_MS + FUND_HOLD_MS)
    return sig


def funding_progress(tr: dict, cd: Candles, now_ms: int) -> dict | None:
    """Açık fonlama işlemini kapanmış mumlarla ilerlet. Kapandıysa {'exit', 'r', 'why'}."""
    d, entry, stop, tgt = tr["direction"], tr["entry"], tr["stop"], tr["target"]
    risk = abs(entry - stop)
    for i in np.where((cd.t > tr["bar_ms"]) & (cd.t + BAR_MS <= now_ms))[0]:
        if (d == 1 and cd.l[i] <= stop) or (d == -1 and cd.h[i] >= stop):
            return {"exit": stop, "r": -1.0, "why": "stop"}
        if (d == 1 and cd.h[i] >= tgt) or (d == -1 and cd.l[i] <= tgt):
            return {"exit": tgt, "r": FUND_TARGET_R, "why": "hedef (2R)"}
        if int(cd.t[i]) + BAR_MS >= tr["end_ms"]:
            x = float(cd.c[i])
            return {"exit": x, "r": d * (x - entry) / risk, "why": "24 saat doldu"}
    return None


async def fetch_funding(md, coin: str, days: int = 33) -> tuple[np.ndarray, np.ndarray]:
    start = int(time.time() * 1000) - days * 86_400_000
    rows: dict[int, float] = {}
    for _ in range(4):
        d = await md.post("https://api.hyperliquid.xyz/info",
                          {"type": "fundingHistory", "coin": coin, "startTime": start}, venue="hyperliquid")
        if not d:
            break
        for x in d:
            rows[int(x["time"]) // 3_600_000 * 3_600_000] = float(x["fundingRate"])
        if len(d) < 500:
            break
        start = int(d[-1]["time"]) + 1
    ks = sorted(rows)
    return np.array(ks, dtype=np.int64), np.array([rows[k] for k in ks])
