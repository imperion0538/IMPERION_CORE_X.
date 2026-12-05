"""Yayınlanmış gün içi stratejilerin, YAYINDAKİ parametrelerle (bizim tarafımızdan ayar yok) testi.

1) Gürültü alanı momentumu — Zarattini, Aziz, Barbon (2024) "Beat the Market" (SPY, Sharpe 1,33):
   σ(t,HH:MM) = son 14 seansta |fiyat(HH:MM)/açılış − 1| ortalaması
   Üst = max(Açılış, ÖncekiKapanış)·(1+σ), Alt = min(Açılış, ÖncekiKapanış)·(1−σ)
   Karar yalnız HH:00 ve HH:30'da: fiyat > Üst → long, < Alt → short.
   Çıkış: long için fiyat < max(Üst, VWAP) (short için simetrik), ters banda geçişte ters pozisyon, seans sonu kapat.
2) Piyasa gün içi momentumu — Gao, Han, Li, Zhou (2018, JFE): (önceki kapanış → ilk 30 dk) getirisinin
   işaretiyle son 30 dk işlem.
3) Bitcoin saat etkisi — Quantpedia: 21:00 UTC al, 23:00 UTC sat.
Maliyet: her yön kripto %0,05, Nasdaq/altın %0,02. Sonuç: günlük getiri serisi → yıllık getiri, Sharpe, maxDD.
Çalıştırma: python -m research.literature
"""
from __future__ import annotations

import pathlib

import numpy as np
import pandas as pd

from . import data
from .strategies import COST


def sessions(df: pd.DataFrame, tz: str, start: str, end: str) -> list[pd.DataFrame]:
    loc = df.index.tz_convert(tz)
    hm = loc.hour * 60 + loc.minute
    s_m = int(start[:2]) * 60 + int(start[3:])
    e_m = int(end[:2]) * 60 + int(end[3:])
    if e_m <= s_m:  # 24 saatlik seans (kripto, UTC günü)
        key = loc.normalize()
        mask = np.ones(len(df), bool)
    else:
        key = loc.normalize()
        mask = (hm >= s_m) & (hm < e_m)
    out = []
    for _, g in df[mask].groupby(key[mask]):
        if len(g) >= 4:
            out.append(g)
    return out


def noise_area(df: pd.DataFrame, key: str, tz: str, start: str, end: str, step_dec: int = 30,
               lookback: int = 14) -> pd.Series:
    cost = COST[key]
    ss = sessions(df, tz, start, end)
    bar_min = int(pd.Series(df.index).diff().dt.total_seconds().div(60).mode()[0])
    step_dec = max(step_dec, bar_min)
    moves_hist: list[dict] = []
    prev_close = None
    daily = {}
    for g in ss:
        o = float(g["o"].iloc[0])
        # karar anı: mum kapanışı HH:00/HH:30'a denk gelen mumlar (seansın ilk mumu hariç)
        close_t = g.index + pd.Timedelta(minutes=bar_min)
        mins_from_open = ((close_t - g.index[0]).total_seconds() // 60).astype(int)
        dec = np.where((mins_from_open % step_dec == 0) & (mins_from_open > 0))[0]
        moves = {int(mins_from_open[i]): abs(float(g["c"].iloc[i]) / o - 1) for i in dec}
        tp = (g["h"] + g["l"] + g["c"]) / 3
        vol = g["v"].where(g["v"] > 0, 1e-9)
        vwap = ((tp * vol).cumsum() / vol.cumsum()).values
        pnl = 0.0
        if len(moves_hist) >= lookback and prev_close is not None:
            hist = moves_hist[-lookback:]
            pos, entry = 0, 0.0
            for i in dec:
                k = int(mins_from_open[i])
                vals = [h[k] for h in hist if k in h]
                if len(vals) < lookback // 2:
                    continue
                sig = float(np.mean(vals))
                up = max(o, prev_close) * (1 + sig)
                lo = min(o, prev_close) * (1 - sig)
                p = float(g["c"].iloc[i])
                if pos == 1 and p < max(up, vwap[i]):
                    pnl += p / entry - 1 - 2 * cost
                    pos = 0
                elif pos == -1 and p > min(lo, vwap[i]):
                    pnl += 1 - p / entry - 2 * cost
                    pos = 0
                if pos == 0:
                    if p > up:
                        pos, entry = 1, p
                    elif p < lo:
                        pos, entry = -1, p
            if pos:
                p = float(g["c"].iloc[-1])
                pnl += (p / entry - 1 if pos == 1 else 1 - p / entry) - 2 * cost
        daily[g.index[0].normalize()] = pnl
        moves_hist.append(moves)
        prev_close = float(g["c"].iloc[-1])
    return pd.Series(daily)


def gao_momentum(df: pd.DataFrame, key: str, tz: str, start: str, end: str, first_min: int = 30,
                 last_min: int = 30) -> pd.Series:
    cost = COST[key]
    bar_min = int(pd.Series(df.index).diff().dt.total_seconds().div(60).mode()[0])
    first_min, last_min = max(first_min, bar_min), max(last_min, bar_min)
    prev_close = None
    out = {}
    for g in sessions(df, tz, start, end):
        nf, nl = first_min // bar_min, last_min // bar_min
        if prev_close is not None and len(g) > nf + nl:
            r1 = float(g["c"].iloc[nf - 1]) / prev_close - 1
            entry = float(g["c"].iloc[-nl - 1])
            exitp = float(g["c"].iloc[-1])
            d = np.sign(r1)
            out[g.index[0].normalize()] = d * (exitp / entry - 1) - (2 * cost if d else 0)
        prev_close = float(g["c"].iloc[-1])
    return pd.Series(out)


def hour_window(df: pd.DataFrame, key: str, h_in: int, h_out: int) -> pd.Series:
    cost = COST[key]
    c = df["c"]
    t_in = c[(c.index.hour == h_in - 1) & (c.index.minute == 45)]  # 21:00'da kapanan mumun kapanışı
    t_out = c[(c.index.hour == h_out - 1) & (c.index.minute == 45)]
    a = pd.Series(t_in.values, index=t_in.index.normalize())
    b = pd.Series(t_out.values, index=t_out.index.normalize())
    j = pd.concat([a, b], axis=1, keys=["i", "o"]).dropna()
    return j["o"] / j["i"] - 1 - 2 * cost


def report(name: str, r: pd.Series, periods: int = 365) -> list[str]:
    r = r.dropna()
    if r.empty:
        return [f"| {name} | — | | | | | |"]
    traded = r[r != 0]
    ann = r.mean() * periods
    sh = r.mean() / r.std() * np.sqrt(periods) if r.std() > 0 else 0
    eq = (1 + r).cumprod()
    dd = float((eq / eq.cummax() - 1).min())
    third = len(r) // 3
    parts = [r.iloc[:third], r.iloc[third:2 * third], r.iloc[2 * third:]]
    sh3 = " / ".join(f"{(p.mean() / p.std() * np.sqrt(periods)) if p.std() > 0 else 0:+.2f}" for p in parts)
    yearly = " · ".join(f"{y}: {v * 100:+.0f}%" for y, v in r.groupby(r.index.year).sum().items())
    return [f"| {name} | {len(traded)} | {ann * 100:+.1f}% | {sh:+.2f} | {sh3} | {dd * 100:.0f}% | {yearly} |"]


def main() -> None:
    btc, eth, gold, nq = (data.load(k) for k in ("BTC", "ETH", "GOLD", "NASDAQ"))
    rows = ["# Literatür stratejileri — yayındaki parametrelerle, maliyet dahil", "",
            "Sharpe (3 dönem) = verinin ilk/orta/son üçte birindeki Sharpe; tutarlılık göstergesi.", "",
            "| Strateji · piyasa | İşlem günü | Yıllık getiri | Sharpe | Sharpe (3 dönem) | Maks. düşüş | Yıllar |",
            "|---|---|---|---|---|---|---|"]
    tests = [
        ("Gürültü alanı · NASDAQ (1s, 10:00–16:00 NY)", lambda: noise_area(nq, "NASDAQ", "America/New_York", "10:00", "16:00", 60), 252),
        ("Gürültü alanı · ALTIN (08:30–16:00 NY)", lambda: noise_area(gold, "GOLD", "America/New_York", "08:30", "16:00"), 252),
        ("Gürültü alanı · BTC (NY seansı 09:30–16:00)", lambda: noise_area(btc, "BTC", "America/New_York", "09:30", "16:00"), 252),
        ("Gürültü alanı · ETH (NY seansı 09:30–16:00)", lambda: noise_area(eth, "ETH", "America/New_York", "09:30", "16:00"), 252),
        ("Gürültü alanı · BTC (UTC günü)", lambda: noise_area(btc, "BTC", "UTC", "00:00", "00:00"), 365),
        ("Gürültü alanı · ETH (UTC günü)", lambda: noise_area(eth, "ETH", "UTC", "00:00", "00:00"), 365),
        ("Gao momentum · NASDAQ (1s yaklaşık)", lambda: gao_momentum(nq, "NASDAQ", "America/New_York", "10:00", "16:00", 60, 60), 252),
        ("Gao momentum · ALTIN", lambda: gao_momentum(gold, "GOLD", "America/New_York", "08:30", "13:30"), 252),
        ("Gao momentum · BTC (NY seansı)", lambda: gao_momentum(btc, "BTC", "America/New_York", "09:30", "16:00"), 252),
        ("Gao momentum · ETH (NY seansı)", lambda: gao_momentum(eth, "ETH", "America/New_York", "09:30", "16:00"), 252),
        ("Saat etkisi 21–23 UTC · BTC", lambda: hour_window(btc, "BTC", 21, 23), 365),
        ("Saat etkisi 21–23 UTC · ETH", lambda: hour_window(eth, "ETH", 21, 23), 365),
    ]
    for name, fn, per in tests:
        rows += report(name, fn(), per)
        print(rows[-1], flush=True)
    out = pathlib.Path(__file__).parent / "LITERATURE.md"
    out.write_text("\n".join(rows) + "\n")
    print("yazıldı:", out)


if __name__ == "__main__":
    main()
