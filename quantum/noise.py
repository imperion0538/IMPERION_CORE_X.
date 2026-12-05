"""Gün içi gürültü alanı momentumu (Zarattini, Aziz, Barbon 2024) — kripto NY seansı.

σ(HH:MM) = son 14 seansta |fiyat(HH:MM)/açılış − 1| ortalaması
Üst = max(Açılış, ÖncekiKapanış)·(1+σ) · Alt = min(Açılış, ÖncekiKapanış)·(1−σ)
Karar yalnız HH:00/HH:30 kapanışlarında: fiyat > Üst → long, < Alt → short.
Çıkış: long için fiyat < max(Üst, VWAP), short için fiyat > min(Alt, VWAP); seans sonunda kapat.
Araştırma (research/LITERATURE.md): brüt kârlı, kârlılık işlem maliyetine çok duyarlı (≤ %0,02/yön gerekir).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np

from .data import Candles

TZ = ZoneInfo("America/New_York")
START_M, END_M = 9 * 60 + 30, 16 * 60
BAR_MIN = 15
STEP = 30
LOOKBACK = 14
NOISE_MARKETS = ("BTC", "ETH")


@dataclass
class NoiseDay:
    market: str
    date: str
    in_session: bool
    open: float | None = None
    prev_close: float | None = None
    upper: float | None = None
    lower: float | None = None
    vwap: float | None = None
    price: float | None = None
    position: int = 0               # hedef pozisyon: 1 / -1 / 0
    entry: float | None = None
    last_decision_ms: int | None = None
    trades: list[dict] = field(default_factory=list)  # bugünkü kapanmış işlemler (brüt getiri)
    ready: bool = False             # 14 seanslık geçmiş var mı


def _sessions(cd: Candles) -> list[tuple[str, np.ndarray]]:
    out: dict[str, list[int]] = {}
    for i, t in enumerate(cd.t):
        d = datetime.fromtimestamp(int(t) / 1000, TZ)
        m = d.hour * 60 + d.minute
        if d.weekday() < 7 and START_M <= m < END_M:
            out.setdefault(d.strftime("%Y-%m-%d"), []).append(i)
    return [(k, np.array(v)) for k, v in out.items()]


def _decisions(cd: Candles, idx: np.ndarray) -> dict[int, int]:
    """karar dakikası (açılıştan itibaren) → mum indeksi (kapanışı HH:00/HH:30)."""
    t0 = int(cd.t[idx[0]])
    out = {}
    for i in idx:
        k = int((int(cd.t[i]) + BAR_MIN * 60_000 - t0) // 60_000)
        if k > 0 and k % STEP == 0:
            out[k] = int(i)
    return out


def evaluate(market: str, cd: Candles, now_ms: int) -> NoiseDay:
    """Bugünkü (veya en son) NY seansının durumunu yalnız kapanmış mumlarla yeniden oynat."""
    closed_mask = cd.t + BAR_MIN * 60_000 <= now_ms
    sess = _sessions(cd)
    today = datetime.fromtimestamp(now_ms / 1000, TZ)
    today_key = today.strftime("%Y-%m-%d")
    m_now = today.hour * 60 + today.minute
    in_session = START_M <= m_now < END_M
    if not sess:
        return NoiseDay(market, today_key, in_session)
    if sess[-1][0] != today_key:
        # bugünün seansı başlamadı: son seansı gösterme, yalnız hazırlık bilgisi
        return NoiseDay(market, today_key, in_session, prev_close=float(cd.c[sess[-1][1][-1]]),
                        ready=len(sess) >= LOOKBACK)
    hist = sess[-1 - LOOKBACK:-1]
    key, idx = sess[-1]
    idx = idx[closed_mask[idx]]
    day = NoiseDay(market, key, in_session, ready=len(hist) >= LOOKBACK)
    if not len(idx) or len(sess) < 2:
        return day
    o = float(cd.o[sess[-1][1][0]])
    pc = float(cd.c[sess[-2][1][-1]])
    day.open, day.prev_close = o, pc
    moves: dict[int, list[float]] = {}
    for _, hidx in hist:
        ho = float(cd.o[hidx[0]])
        for k, i in _decisions(cd, hidx).items():
            moves.setdefault(k, []).append(abs(float(cd.c[i]) / ho - 1))
    tp = (cd.h[idx] + cd.l[idx] + cd.c[idx]) / 3
    v = np.where(cd.v[idx] > 0, cd.v[idx], 1e-9)
    vw = np.cumsum(tp * v) / np.cumsum(v)
    pos_of = {int(i): j for j, i in enumerate(idx)}
    pos, entry = 0, 0.0
    for k, i in sorted(_decisions(cd, sess[-1][1]).items()):
        if i not in pos_of or len(moves.get(k, [])) < LOOKBACK // 2:
            continue
        sig = float(np.mean(moves[k]))
        up, lo = max(o, pc) * (1 + sig), min(o, pc) * (1 - sig)
        p, w = float(cd.c[i]), float(vw[pos_of[i]])
        if pos == 1 and p < max(up, w):
            day.trades.append({"d": 1, "entry": entry, "exit": p, "ret": p / entry - 1})
            pos = 0
        elif pos == -1 and p > min(lo, w):
            day.trades.append({"d": -1, "entry": entry, "exit": p, "ret": 1 - p / entry})
            pos = 0
        if pos == 0 and day.ready:
            if p > up:
                pos, entry = 1, p
            elif p < lo:
                pos, entry = -1, p
        day.upper, day.lower, day.vwap, day.price = up, lo, w, p
        day.last_decision_ms = int(cd.t[i]) + BAR_MIN * 60_000
    if not in_session and pos and m_now >= END_M:
        p = float(cd.c[idx[-1]])
        day.trades.append({"d": pos, "entry": entry, "exit": p, "ret": pos * (p / entry - 1)})
        pos = 0
    day.position, day.entry = pos, (entry if pos else None)
    if day.price is None:
        day.price = float(cd.c[idx[-1]])
    return day
