"""Strateji katmanı: veri → özellik → süperpozisyon → çöküş → kurulum + not."""
from __future__ import annotations

import asyncio
import time
from dataclasses import asdict, dataclass, field

from . import liquidity, qengine, sessions
from .config import MARKETS, TP1_MIN_R, Market
from .data import Candles, MarketData, NewsCalendar
from .features import FeatureSet, build

COST_PER_SIDE = 0.0005  # ölçümde komisyon + kayma (tek yön)
VOLZ_MIN = 0.6


@dataclass
class Setup:
    market: str
    state: str
    direction: int
    grade: str
    entry: float
    stop: float
    tps: list[float]
    tp_tags: list[str]
    r_levels: list[float]
    prob: float
    ev_r: float | None
    p_tp1: float | None
    samples: int
    stop_pct: float
    session: str | None
    htf: dict[str, float]
    warnings: list[str] = field(default_factory=list)
    created: float = field(default_factory=time.time)
    bar_time: int = 0
    checks: dict = field(default_factory=dict)

    @property
    def side(self) -> str:
        return "LONG" if self.direction == 1 else "SHORT"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Analysis:
    market: Market
    price: float
    f15: dict
    f1h: dict
    f4h: dict
    dirs: dict[str, float]
    qstate: qengine.QuantumState
    levels_above: list[liquidity.Level]
    levels_below: list[liquidity.Level]
    break_up: float
    break_down: float
    sweep: tuple[str | None, float | None]
    setups: list[Setup]
    bar_time: int
    change_24h: float
    live: bool
    sources: list = field(default_factory=list)


def _grade(prob: float, sim: qengine.TradeSim | None, align: int, vwap_ok: bool, volz_ok: bool,
           session_ok: bool, news: str | None) -> str:
    """A+ / A / B.

    A  = 1S ve 4S işlem yönünde + fiyat 15m VWAP'ın doğru tarafında + hacim Z ≥ 0,6
    A+ = A + durum olasılığı ≥ %40 + analog EV ≥ +0,20R + P(TP1) ≥ %42 + Londra/NY seansı
    B  = diğerleri (bildirilmez, öğrenme için kaydedilir)
    """
    if news or align < 2 or not vwap_ok or not volz_ok:
        return "B"
    ev = sim.ev_r if sim else None
    p1 = sim.p_tp1 if sim else None
    if ev is not None and ev < -0.05:
        return "B"
    if prob >= 0.40 and session_ok and ev is not None and ev >= 0.20 and p1 >= 0.42:
        return "A+"
    return "A"


async def analyse(data: MarketData, mk: Market, prior: dict[str, float] | None = None,
                  news: NewsCalendar | None = None) -> Analysis:
    now_ms = int(time.time() * 1000)
    m15, h1, h4 = await asyncio.gather(
        data.candles(mk, "15m", 3000), data.candles(mk, "1h", 600), data.candles(mk, "4h", 400))
    m15, h1, h4 = m15.closed(now_ms, "15m"), h1.closed(now_ms, "1h"), h4.closed(now_ms, "4h")
    if len(m15) < 300 or len(h1) < 150 or len(h4) < 130:
        raise RuntimeError(f"{mk.key}: yetersiz veri (15m {len(m15)}, 1S {len(h1)}, 4S {len(h4)})")
    f15, f1, f4 = build(m15), build(h1), build(h4)
    sw = liquidity.sweep(m15)
    ev = qengine.evidence(f15, sw[0])
    dirs = {"15m": f15.direction(), "1h": f1.direction(), "4h": f4.direction()}
    qs = qengine.superpose(ev, dirs, prior)
    atr15 = float(f15.atr[-1])
    price = float(m15.c[-1])
    levels = liquidity.collect(h1, h4, m15, atr15)
    above = [lv for lv in levels if lv.price > price][:4]
    below = [lv for lv in reversed(levels) if lv.price < price][:4]
    setups: list[Setup] = []
    sess = sessions.session_now()
    blocking_news = news.blocking() if news else None
    # piyasa açık ve son mum taze mi (vadeli kontratlarda hafta sonu / seans arası)
    live = (now_ms - int(m15.t[-1]) < 3 * 900_000 and float(m15.v[-8:].sum()) > 0
            and float(m15.h[-8:].max() - m15.l[-8:].min()) > 0)
    for s, e in ev.items():
        if not live or not e.trigger or s == "YATAY":
            continue
        d = qengine.STATE_DIR[s]
        entry = price
        stop = float(e.stop_ref - d * 0.2 * atr15)
        dist = abs(entry - stop)
        if dist < atr15:
            stop = entry - d * atr15
            dist = atr15
        if dist > 4 * atr15 or (stop - entry) * d >= 0:
            continue
        tgt = liquidity.targets(levels, entry, dist, d, TP1_MIN_R)
        r_lv = [round(abs(p - entry) / dist, 2) for p, _ in tgt]
        tps = [p for p, _ in tgt]
        tags = [t for _, t in tgt]
        cost_r = 2 * COST_PER_SIDE * entry / dist
        sim = qengine.analog_universes(f15, d, dist / atr15, tuple(r_lv), cost_r=cost_r)
        align = sum(1 for tf in ("1h", "4h") if dirs[tf] * d >= 0.15)
        vwap_ok = (entry - float(f15.vwap[-1])) * d > 0
        volz_ok = float(f15.vol_z[-1]) >= VOLZ_MIN
        session_ok = sess in ("Londra", "New York")
        grade = _grade(qs.probs[s], sim, align, vwap_ok, volz_ok, session_ok, blocking_news)
        warnings = []
        if blocking_news:
            warnings.append(f"Haber penceresi (±30 dk): {blocking_news}")
        if not session_ok:
            warnings.append("Seans dışı (Londra 07–11 / NY 12:30–17 UTC) — likidite düşük olabilir.")
        setups.append(Setup(
            market=mk.key, state=s, direction=d, grade=grade, entry=entry, stop=stop, tps=tps, tp_tags=tags,
            r_levels=r_lv, prob=qs.probs[s], ev_r=sim.ev_r if sim else None, p_tp1=sim.p_tp1 if sim else None,
            samples=sim.samples if sim else 0, stop_pct=dist / entry * 100, session=sess,
            htf={"1h": dirs["1h"], "4h": dirs["4h"]}, warnings=warnings, bar_time=int(m15.t[-1]),
            checks={"htf": align == 2, "vwap": vwap_ok, "volz": volz_ok},
        ))
    setups.sort(key=lambda x: ({"A+": 0, "A": 1, "B": 2}[x.grade], -(x.ev_r or 0)))
    day_ago_t = int(m15.t[-1]) - 86_400_000
    j = int(min(range(len(m15)), key=lambda k: abs(int(m15.t[k]) - day_ago_t)))
    day_ago = m15.c[j]
    return Analysis(
        market=mk, price=price, f15=f15.last, f1h=f1.last, f4h=f4.last, dirs=dirs, qstate=qs,
        levels_above=above, levels_below=below,
        break_up=float(m15.h[-24:].max()), break_down=float(m15.l[-24:].min()),
        sweep=sw, setups=setups, bar_time=int(m15.t[-1]),
        change_24h=(price / day_ago - 1) * 100 if day_ago else 0.0, live=live,
        sources=list(data.status.get(mk.key, [])),
    )


async def analyse_all(data: MarketData, priors: dict[str, dict[str, float]],
                      news: NewsCalendar | None = None) -> dict[str, Analysis | Exception]:
    keys = list(MARKETS)
    res = await asyncio.gather(*(analyse(data, MARKETS[k], priors.get(k), news) for k in keys),
                               return_exceptions=True)
    return dict(zip(keys, res))


__all__ = ["Analysis", "Setup", "analyse", "analyse_all", "Candles", "FeatureSet"]
