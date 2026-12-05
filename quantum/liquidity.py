"""Likidite katmanı: PDH/PDL, Asya aralığı, 1H/4H swing seviyeleri, eşit tepe/dip, süpürmeler."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np

from .data import Candles
from .features import swings


@dataclass
class Level:
    price: float
    kind: str  # PDH, PDL, ASYA-Y, ASYA-D, 1H-SWING-H, 4H-SWING-L, EQH, EQL ...

    def __repr__(self) -> str:  # pragma: no cover
        return f"{self.kind}@{self.price:.2f}"


def _day(ts_ms: int) -> int:
    return int(ts_ms // 86_400_000)


def daily_levels(h1: Candles) -> list[Level]:
    """Önceki günün tepe/dibi ve bugünkü Asya aralığı (UTC 00–07)."""
    if not len(h1):
        return []
    days = np.array([_day(t) for t in h1.t])
    today = days[-1]
    out: list[Level] = []
    prev = days == today - 1
    if prev.any():
        out += [Level(float(h1.h[prev].max()), "PDH"), Level(float(h1.l[prev].min()), "PDL")]
    hours = np.array([datetime.fromtimestamp(t / 1000, tz=timezone.utc).hour for t in h1.t])
    asia = (days == today) & (hours < 7)
    if asia.any():
        out += [Level(float(h1.h[asia].max()), "ASYA-Y"), Level(float(h1.l[asia].min()), "ASYA-D")]
    return out


def swing_levels(cd: Candles, tag: str, left: int = 3, right: int = 3, keep: int = 8) -> list[Level]:
    hi, lo = swings(cd.h, cd.l, left, right)
    out = [Level(float(cd.h[i]), f"{tag}-TEPE") for i in hi[-keep:]]
    out += [Level(float(cd.l[i]), f"{tag}-DİP") for i in lo[-keep:]]
    return out


def equal_levels(cd: Candles, atr_val: float, tol_atr: float = 0.15, lookback: int = 120) -> list[Level]:
    """Eşit tepe/dip (likidite havuzu) — son swingler arasında tolerans içinde eşleşenler."""
    n = min(lookback, len(cd))
    seg = Candles(cd.t[-n:], cd.o[-n:], cd.h[-n:], cd.l[-n:], cd.c[-n:], cd.v[-n:])
    hi, lo = swings(seg.h, seg.l, 3, 3)
    out: list[Level] = []
    tol = tol_atr * atr_val
    for idx, arr, kind in ((hi, seg.h, "EQH"), (lo, seg.l, "EQL")):
        vals = [arr[i] for i in idx]
        for i in range(len(vals)):
            for j in range(i + 1, len(vals)):
                if abs(vals[i] - vals[j]) <= tol:
                    out.append(Level(float((vals[i] + vals[j]) / 2), kind))
    return out


def sweep(cd: Candles, lookback: int = 24) -> tuple[str | None, float | None]:
    """Son mumda likidite süpürmesi: önceki aralığın dışına iğne atıp içeride kapanış.

    Dönüş: ("DİP", süpürülen seviye) / ("TEPE", seviye) / (None, None)
    """
    if len(cd) < lookback + 2:
        return None, None
    for k in (1, 2, 3):  # son 3 mumdan birinde
        i = len(cd) - k
        prev_lo = cd.l[i - lookback:i].min()
        prev_hi = cd.h[i - lookback:i].max()
        if cd.l[i] < prev_lo and cd.c[-1] > prev_lo:
            return "DİP", float(prev_lo)
        if cd.h[i] > prev_hi and cd.c[-1] < prev_hi:
            return "TEPE", float(prev_hi)
    return None, None


def collect(h1: Candles, h4: Candles, m15: Candles, atr15: float) -> list[Level]:
    levels = daily_levels(h1) + swing_levels(h1, "1S") + swing_levels(h4, "4S", 2, 2) + equal_levels(m15, atr15)
    # aynı bölgedeki seviyeleri birleştir (0.25 ATR)
    levels.sort(key=lambda x: x.price)
    merged: list[Level] = []
    for lv in levels:
        if merged and abs(lv.price - merged[-1].price) <= 0.25 * atr15:
            if lv.kind not in merged[-1].kind:
                merged[-1] = Level(merged[-1].price, merged[-1].kind + "+" + lv.kind)
            continue
        merged.append(lv)
    return merged


def targets(levels: list[Level], entry: float, risk: float, direction: int,
            tp1_min_r: float = 1.5, max_r: float = 6.0) -> list[tuple[float, str]]:
    """TP1/TP2/TP3: likiditeye oturur, yoksa 1.5R/2.5R/3.5R. TP1 ≥ 1.5R zorunlu."""
    cands = sorted(
        [(abs(lv.price - entry) / risk, lv) for lv in levels
         if (lv.price - entry) * direction > 0 and abs(lv.price - entry) / risk <= max_r],
        key=lambda x: x[0],
    )
    out: list[tuple[float, str]] = []
    mins = [tp1_min_r, None, None]
    defaults = [1.5, 2.5, 3.5]
    last_r = 0.0
    for k in range(3):
        need = mins[k] if mins[k] is not None else last_r + 0.5
        need = max(need, last_r + 0.5) if k else need
        pick = next(((r, lv) for r, lv in cands if r >= need), None)
        if pick is not None:
            r, lv = pick
            # hedefi seviyenin biraz önüne koy (dolma olasılığı için %3 R)
            r_adj = max(need, r - 0.03)
            out.append((entry + direction * r_adj * risk, lv.kind))
            last_r = r_adj
        else:
            r_def = max(defaults[k], need)
            out.append((entry + direction * r_def * risk, f"{r_def:.1f}R"))
            last_r = r_def
    return out
