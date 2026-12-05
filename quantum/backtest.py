"""Walk-forward kontrol: son N adet 15m mumda tetikleri geriye dönük üretir, gerçek ileri yolla çözer.

Kullanım:  python -m quantum.backtest [bars=1500] [BTC ETH NASDAQ GOLD]
Her nokta yalnız o ana kadarki veriyle hesaplanır (geleceğe bakış yok).
"""
from __future__ import annotations

import asyncio
import sys
import time

import numpy as np

from . import liquidity, qengine
from .config import MARKETS
from .data import Candles, HyperliquidClient
from .features import build

HORIZON = 48
COST = 0.0005


def _sub(cd: Candles, a: int, b: int | None = None) -> Candles:
    """cd[:a] (tek argüman) veya cd[a:b]."""
    if b is None:
        a, b = 0, a
    return Candles(cd.t[a:b], cd.o[a:b], cd.h[a:b], cd.l[a:b], cd.c[a:b], cd.v[a:b])


def _htf_dir(cd: Candles, t_cut: int) -> float:
    step = int(cd.t[1] - cd.t[0])
    j = int(np.searchsorted(cd.t, t_cut - step, side="right"))  # yalnız kapanmış üst zaman mumları
    return build(_sub(cd, j)).direction() if j > 150 else 0.0


async def run_market(client: HyperliquidClient, key: str, bars: int) -> list[dict]:
    mk = MARKETS[key]
    now = int(time.time() * 1000)
    m15 = (await client.candles(mk.coin, "15m", 5000)).closed(now, "15m")
    h1 = (await client.candles(mk.coin, "1h", 1500)).closed(now, "1h")
    h4 = (await client.candles(mk.coin, "4h", 500)).closed(now, "4h")
    out, last = [], -99
    n = len(m15)
    for i in range(max(400, n - bars), n - HORIZON):
        s = _sub(m15, max(0, i - 1200), i)
        f = build(s)
        for st, e in qengine.evidence(f, liquidity.sweep(s)[0]).items():
            if not e.trigger or st == "YATAY" or i - last < 8:
                continue
            d = qengine.STATE_DIR[st]
            a = f.atr[-1]
            entry = s.c[-1]
            stop = e.stop_ref - d * 0.2 * a
            dist = max(abs(entry - stop), a)
            if dist > 4 * a:
                continue
            rl = (1.5, 2.5, 3.5)
            cost = 2 * COST * entry / dist
            align = sum(1 for D in (_htf_dir(h1, int(m15.t[i - 1])), _htf_dir(h4, int(m15.t[i - 1])))
                        if D * d >= 0.15)
            sim = qengine.analog_universes(f, d, dist / a, rl, cost_r=cost)
            r, *_ = qengine.simulate_trade(m15.h[i:i + HORIZON], m15.l[i:i + HORIZON], m15.c[i:i + HORIZON],
                                           entry, dist, d, rl, cost_r=cost)
            vwap_ok = (entry - float(f.vwap[-1])) * d > 0
            volz_ok = float(f.vol_z[-1]) >= 0.6
            out.append({"market": key, "state": st, "dir": d, "align": align, "ev": sim.ev_r if sim else None,
                        "a_rule": align == 2 and vwap_ok and volz_ok, "r": float(r)})
            last = i
    return out


def summary(rs: list[float]) -> str:
    if not rs:
        return "n=0"
    v = np.array(rs)
    return f"n={len(v)} kazanç={np.mean(v > 0) * 100:.0f}% ort={v.mean():+.2f}R toplam={v.sum():+.1f}R"


async def main(argv: list[str]) -> None:
    bars = int(argv[0]) if argv and argv[0].isdigit() else 1500
    keys = [a.upper() for a in argv if not a.isdigit()] or list(MARKETS)
    client = HyperliquidClient()
    allr: list[dict] = []
    for k in keys:
        res = await run_market(client, k, bars)
        allr += res
        print(f"{k:7s} tümü        {summary([x['r'] for x in res])}")
        print(f"{k:7s} HTF uyumlu  {summary([x['r'] for x in res if x['align'] == 2])}")
        print(f"{k:7s} A kuralı    {summary([x['r'] for x in res if x['a_rule']])}")
    print(f"TOPLAM  HTF uyumlu  {summary([x['r'] for x in allr if x['align'] == 2])}")
    print(f"TOPLAM  A kuralı    {summary([x['r'] for x in allr if x['a_rule']])}")
    await client.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
