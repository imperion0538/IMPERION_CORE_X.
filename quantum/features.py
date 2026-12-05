"""Özellik katmanı: ısı, regresyon Z, ATR, verimlilik, kompozit trend, göreli hacim, yapı."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .data import Candles


def ema(x: np.ndarray, n: int) -> np.ndarray:
    out = np.empty_like(x)
    if not len(x):
        return out
    a = 2.0 / (n + 1)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def sma(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) < n:
        return np.full_like(x, np.nan)
    c = np.cumsum(np.insert(x, 0, 0.0))
    out = np.full_like(x, np.nan)
    out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def atr(cd: Candles, n: int = 14) -> np.ndarray:
    prev = np.concatenate(([cd.c[0]], cd.c[:-1]))
    tr = np.maximum(cd.h - cd.l, np.maximum(abs(cd.h - prev), abs(cd.l - prev)))
    out = np.empty_like(tr)
    out[0] = tr[0]
    for i in range(1, len(tr)):  # Wilder
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def rolling_max(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, np.nan)
    if len(x) >= n:
        w = np.lib.stride_tricks.sliding_window_view(x, n)
        out[n - 1:] = w.max(axis=1)
    return out


def rolling_min(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, np.nan)
    if len(x) >= n:
        w = np.lib.stride_tricks.sliding_window_view(x, n)
        out[n - 1:] = w.min(axis=1)
    return out


def heat(cd: Candles, n: int = 50) -> np.ndarray:
    """Fiyat ısısı 0–100: kapanışın son n mumluk aralıktaki konumu (EMA3 yumuşatılmış)."""
    hi, lo = rolling_max(cd.h, n), rolling_min(cd.l, n)
    rng = np.where((hi - lo) > 0, hi - lo, np.nan)
    raw = np.clip((cd.c - lo) / rng * 100.0, 0, 100)
    raw = np.where(np.isnan(raw), 50.0, raw)
    return ema(raw, 3)


def regression(c: np.ndarray, n: int = 100) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Kayan doğrusal regresyon: (çizgi değeri, eğim/bar, Z = (kapanış−çizgi)/artık std)."""
    line = np.full_like(c, np.nan)
    slope = np.full_like(c, np.nan)
    z = np.full_like(c, np.nan)
    if len(c) < n:
        return line, slope, z
    x = np.arange(n, dtype=float)
    xm = x.mean()
    sxx = ((x - xm) ** 2).sum()
    w = np.lib.stride_tricks.sliding_window_view(c, n)
    ym = w.mean(axis=1)
    b = ((w - ym[:, None]) * (x - xm)).sum(axis=1) / sxx
    a = ym - b * xm
    fit_end = a + b * (n - 1)
    resid = w - (a[:, None] + b[:, None] * x)
    sd = resid.std(axis=1)
    sd = np.where(sd > 0, sd, np.nan)
    line[n - 1:] = fit_end
    slope[n - 1:] = b
    z[n - 1:] = (c[n - 1:] - fit_end) / sd
    return line, slope, np.nan_to_num(z)


def efficiency(c: np.ndarray, n: int = 40) -> np.ndarray:
    out = np.zeros_like(c)
    if len(c) <= n:
        return out
    change = np.abs(c[n:] - c[:-n])
    d = np.abs(np.diff(c))
    path = np.convolve(d, np.ones(n), "valid")
    out[n:] = np.where(path > 0, change / path, 0)
    return out


def composite_trend(c: np.ndarray, lengths=(5, 8, 13, 21, 34, 55, 89)) -> np.ndarray:
    """−100..+100: EMA kümesinin dizilimi (tümü boğa sıralı = +100)."""
    es = [ema(c, n) for n in lengths]
    score = np.zeros_like(c)
    pairs = 0
    for i in range(len(es)):
        for j in range(i + 1, len(es)):
            score += np.sign(es[i] - es[j])
            pairs += 1
    return score / pairs * 100.0


def rolling_vwap(cd: Candles, n: int = 48) -> np.ndarray:
    """Kayan VWAP (15m'de 48 mum = 12 saat). Hacim yoksa tipik fiyat."""
    tp = (cd.h + cd.l + cd.c) / 3.0
    v = np.where(cd.v > 0, cd.v, 0.0)
    pv = np.cumsum(np.insert(tp * v, 0, 0.0))
    vs = np.cumsum(np.insert(v, 0, 0.0))
    idx = np.arange(1, len(tp) + 1)
    lo = np.maximum(idx - n, 0)
    num, den = pv[idx] - pv[lo], vs[idx] - vs[lo]
    return np.where(den > 0, num / np.where(den > 0, den, 1), tp)


def volume_z(v: np.ndarray, n: int = 30, min_n: int = 10) -> np.ndarray:
    """Hacim Z-skoru: (hacim − ort) / std, kayan n mum (örnek std)."""
    out = np.zeros_like(v)
    for i in range(min_n - 1, len(v)):
        w = v[max(0, i - n + 1):i + 1]
        sd = w.std(ddof=1)
        out[i] = (v[i] - w.mean()) / sd if sd > 0 else 0.0
    return out


def swings(h: np.ndarray, l: np.ndarray, left: int = 4, right: int = 4) -> tuple[list[int], list[int]]:
    """Onaylı swing tepe/dip indeksleri."""
    highs, lows = [], []
    for i in range(left, len(h) - right):
        if h[i] == h[i - left:i + right + 1].max() and h[i] > h[i - left:i].max():
            highs.append(i)
        if l[i] == l[i - left:i + right + 1].min() and l[i] < l[i - left:i].min():
            lows.append(i)
    return highs, lows


@dataclass
class FeatureSet:
    """Bir zaman dilimi için tüm serilerin son değerleri ve geçmişi."""
    cd: Candles
    atr: np.ndarray
    heat: np.ndarray
    reg_line: np.ndarray
    reg_slope: np.ndarray
    z: np.ndarray
    er: np.ndarray
    cto: np.ndarray
    phi: np.ndarray
    relvol: np.ndarray
    vwap: np.ndarray
    vol_z: np.ndarray
    ema_dir: np.ndarray

    @property
    def last(self) -> dict:
        i = -1
        return {
            "close": float(self.cd.c[i]), "atr": float(self.atr[i]), "heat": float(self.heat[i]),
            "z": float(self.z[i]), "er": float(self.er[i]), "cto": float(self.cto[i]),
            "phi": float(self.phi[i]), "relvol": float(self.relvol[i]),
            "vwap": float(self.vwap[i]), "vol_z": float(self.vol_z[i]),
            "reg_line": float(self.reg_line[i]), "reg_slope_atr": float(self.reg_slope[i] / self.atr[i] * 10)
            if self.atr[i] > 0 else 0.0,
            "ema_dir": float(self.ema_dir[i]),
        }

    def direction(self) -> float:
        """−1..+1 yön skoru: kompozit trend + regresyon eğimi + EMA yönü."""
        d = self.last
        slope = np.clip(d["reg_slope_atr"], -1, 1)
        return float(np.clip(0.4 * d["cto"] / 100 + 0.35 * slope + 0.25 * d["ema_dir"], -1, 1))


def build(cd: Candles) -> FeatureSet:
    a = atr(cd)
    line, slope, z = regression(cd.c)
    cto = composite_trend(cd.c)
    vol_ma = sma(cd.v, 20)
    relvol = np.where(vol_ma > 0, cd.v / vol_ma, 1.0)
    e34 = ema(cd.c, 34)
    ema_dir = np.sign(cd.c - e34) * 0.5 + np.sign(np.diff(e34, prepend=e34[0])) * 0.5
    return FeatureSet(cd=cd, atr=a, heat=heat(cd), reg_line=line, reg_slope=np.nan_to_num(slope), z=z,
                      er=efficiency(cd.c), cto=cto, phi=ema(cto, 20), relvol=np.nan_to_num(relvol, nan=1.0),
                      vwap=rolling_vwap(cd), vol_z=volume_z(cd.v),
                      ema_dir=ema_dir)
