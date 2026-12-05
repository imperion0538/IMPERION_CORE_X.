"""Araştırma koşucusu: 4 strateji ailesi × parametre ızgarası × 4 piyasa, zamana göre 60/20/20 bölme.

Kurallar
- Parametre seçimi YALNIZ eğitim diliminde (%60), aile başına tüm piyasalar birlikte (ortak ayar).
- Doğrulama (%20): seçilen ayarın görmediği dönem. Geçme kriteri: ort ≥ +0,10R, PF ≥ 1,2, n ≥ 60,
  bootstrap %90 alt sınır > 0, ızgaradaki ayarların çoğunluğu doğrulamada pozitif (sağlamlık).
- Final test (%20): yalnız doğrulamayı geçenler için raporlanır; bir kez bakılır.
Çalıştırma: python -m research.run
"""
from __future__ import annotations

import itertools
import pathlib
import sys
import time

import numpy as np
import pandas as pd

from . import data
from .strategies import Bars, funding_contra, orb, sweep, vwap_pullback

MARKETS = ["BTC", "ETH", "GOLD", "NASDAQ"]
RNG = np.random.default_rng(7)


def families():
    yield "A · Açılış aralığı kırılımı", ["BTC", "ETH", "GOLD", "NASDAQ"], [
        dict(session=s, range_min=r, target=t)
        for s, r, t in itertools.product(["LON", "NY"], [15, 30, 60], [1.0, 2.0, None])]
    yield "B · Likidite süpürme + dönüş", ["BTC", "ETH", "GOLD", "NASDAQ"], [
        dict(levels=lv, target=t) for lv, t in itertools.product(["PD", "ASIA", "BOTH"], [1.5, 2.0, 3.0])]
    yield "C · Trendde VWAP geri çekilmesi", ["BTC", "ETH", "GOLD", "NASDAQ"], [
        dict(ema_h=e, target=t) for e, t in itertools.product([50, 100, 200], [1.5, 2.0])]
    yield "D · Fonlama aşırılığı (ters yön)", ["BTC", "ETH"], [
        dict(q=q, session=s, target=t) for q, s, t in itertools.product([0.9, 0.95], ["LON", "NY"], [2.0, None])]


def run_one(fam: str, b: Bars, p: dict, fund: dict) -> list:
    cme = b.key in data.CME
    if fam.startswith("A"):
        if b.step_min > p["range_min"]:
            return []
        return orb(b, p["session"], p["range_min"], p["target"])
    if fam.startswith("B"):
        return sweep(b, p["levels"], p["target"], cme)
    if fam.startswith("C"):
        return vwap_pullback(b, p["ema_h"], p["target"], cme)
    return funding_contra(b, fund[b.key], p["q"], p["session"], p["target"])


def split_of(b: Bars) -> tuple[pd.Timestamp, pd.Timestamp]:
    t0, t1 = b.df.index[0], b.df.index[-1]
    span = t1 - t0
    return t0 + span * 0.6, t0 + span * 0.8


def stats(rs) -> dict:
    v = np.asarray(rs, dtype=float)
    if len(v) == 0:
        return {"n": 0}
    gp, gl = v[v > 0].sum(), -v[v < 0].sum()
    boot = RNG.choice(v, size=(2000, len(v)), replace=True).mean(axis=1)
    eq = np.cumsum(v)
    dd = float((np.maximum.accumulate(np.r_[0, eq]) - np.r_[0, eq]).max())
    return {"n": len(v), "win": float((v > 0).mean()), "avg": float(v.mean()), "sum": float(v.sum()),
            "pf": float(gp / gl) if gl > 0 else float("inf"), "lo90": float(np.percentile(boot, 5)), "dd": dd}


def fmt(s: dict) -> str:
    if not s.get("n"):
        return "—"
    pf = "∞" if np.isinf(s["pf"]) else f"{s['pf']:.2f}"
    return (f"n={s['n']} · %{s['win'] * 100:.0f} · ort {s['avg']:+.3f}R · Σ {s['sum']:+.1f}R · PF {pf} · "
            f"alt90 {s['lo90']:+.3f} · maxDD {s['dd']:.1f}R")


def passes(s: dict) -> bool:
    return s.get("n", 0) >= 60 and s["avg"] >= 0.10 and s["pf"] >= 1.2 and s["lo90"] > 0


def main() -> None:
    t_start = time.time()
    bars = {k: Bars.of(k, data.load(k)) for k in MARKETS}
    fund = {c: data.funding(c) for c in ("BTC", "ETH")}
    cuts = {k: split_of(b) for k, b in bars.items()}

    def part(trades, which):
        out = []
        for tr in trades:
            a, b_ = cuts[tr.market]
            seg = "train" if tr.t < a else "val" if tr.t < b_ else "test"
            if seg == which:
                out.append(tr)
        return out

    lines = ["# Strateji araştırması — sonuçlar", "",
             f"Tarih: {pd.Timestamp.utcnow():%Y-%m-%d %H:%M} UTC · maliyet dahil (kripto %0,05, altın/Nasdaq %0,02 tek yön)", ""]
    lines += ["| Piyasa | Veri | Eğitim → | Doğrulama → | Test → |", "|---|---|---|---|---|"]
    for k, b in bars.items():
        a, c = cuts[k]
        lines.append(f"| {k} | {b.step_min} dk · {len(b.c)} mum | {b.df.index[0]:%Y-%m-%d} | {a:%Y-%m-%d} | {c:%Y-%m-%d} → {b.df.index[-1]:%Y-%m-%d} |")
    summary = []
    for fam, mks, grid in families():
        print(f"\n=== {fam} ({len(grid)} ayar)", flush=True)
        res = []
        for p in grid:
            trades = [tr for k in mks for tr in run_one(fam, bars[k], p, fund)]
            res.append((p, trades))
        scored = []
        for p, tr in res:
            st = stats([x.r for x in part(tr, "train")])
            scored.append((st["avg"] if st.get("n", 0) >= 100 else -9, p, tr))
        scored.sort(key=lambda x: x[0], reverse=True)
        _, best_p, best_tr = scored[0]
        val_pos = sum(1 for _, _, tr in scored if (stats([x.r for x in part(tr, "val")]).get("avg") or -1) > 0)
        robust = val_pos / len(scored)
        tr_s, va_s = stats([x.r for x in part(best_tr, "train")]), stats([x.r for x in part(best_tr, "val")])
        ok = passes(va_s) and robust >= 0.5
        lines += ["", f"## {fam}", f"Seçilen ayar (yalnız eğitimden): `{best_p}`",
                  f"- Eğitim: {fmt(tr_s)}", f"- **Doğrulama: {fmt(va_s)}**",
                  f"- Sağlamlık: ızgaradaki {len(scored)} ayarın %{robust * 100:.0f}'i doğrulamada pozitif",
                  f"- Doğrulama kriteri: {'✅ GEÇTİ' if ok else '❌ geçemedi'}"]
        lines.append("- Piyasa bazında (doğrulama): " + " · ".join(
            f"{k} {fmt(stats([x.r for x in part(best_tr, 'val') if x.market == k]))}" for k in mks))
        if ok:
            te = stats([x.r for x in part(best_tr, "test")])
            lines.append(f"- **Final test (bir kez): {fmt(te)}** → {'✅ ONAY' if passes(te) else '❌ testte tutmadı'}")
            lines.append("- Piyasa bazında (test): " + " · ".join(
                f"{k} {fmt(stats([x.r for x in part(best_tr, 'test') if x.market == k]))}" for k in mks))
        # piyasa bazında en iyi (bilgi amaçlı, aşırı uydurma riski daha yüksek)
        per = []
        for k in mks:
            cand = []
            for p, tr in res:
                st = stats([x.r for x in part(tr, "train") if x.market == k])
                if st.get("n", 0) >= 40:
                    cand.append((st["avg"], p, tr))
            if cand:
                _, pk, trk = max(cand, key=lambda x: x[0])
                per.append(f"  - {k} `{pk}` → doğrulama {fmt(stats([x.r for x in part(trk, 'val') if x.market == k]))}")
        lines += ["- Piyasaya özel en iyi ayar (bilgi amaçlı, aşırı uydurma riski yüksek):"] + per
        summary.append((fam, va_s, ok))
        print("\n".join(lines[-12:]), flush=True)
    lines += ["", "## Özet", "| Aile | Doğrulama | Kriter |", "|---|---|---|"]
    lines += [f"| {f} | {fmt(s)} | {'✅' if ok else '❌'} |" for f, s, ok in summary]
    lines += ["", f"_Süre: {time.time() - t_start:.0f} s_"]
    out = pathlib.Path(__file__).parent / "RESULTS.md"
    out.write_text("\n".join(lines) + "\n")
    print(f"\nyazıldı: {out}")


if __name__ == "__main__":
    sys.exit(main())
