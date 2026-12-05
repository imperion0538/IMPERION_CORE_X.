"""Strateji katmanı: veri → özellik → süperpozisyon → çöküş → kurulum + not + lot planı."""
from __future__ import annotations

import asyncio
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from . import liquidity, qengine, risk
from .config import E8, MARKETS, Market
from .data import AssetCtx, Candles, HyperliquidClient, NewsCalendar
from .features import FeatureSet, build

COST_PER_SIDE = 0.0005  # komisyon + kayma (tek yön)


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
    lot: float
    lots: list[float]
    risk_usd: float
    leverage: float
    max_profit: float
    allowed: bool
    reasons: list[str]
    warnings: list[str]
    session: str | None
    htf: dict[str, float]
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
    ctx: AssetCtx | None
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


VOLZ_MIN = 0.6


def _grade(prob: float, sim: qengine.TradeSim | None, align: int, vwap_ok: bool, volz_ok: bool,
           session_ok: bool, news: str | None) -> str:
    """A+ / A / B.

    A  = 1S ve 4S işlem yönünde + fiyat 15m VWAP'ın doğru tarafında + hacim Z ≥ 0,6
         (45 günlük walk-forward, 4 piyasa: n=44, ort +0,13R, PF 1,25, iki yarı dönemde de pozitif;
          yalnız üst zaman uyumu PF 0,66 idi).
    A+ = A + durum olasılığı ≥ %40 + analog EV ≥ +0,20R + P(TP1) ≥ %42 + Londra/NY seansı.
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


def _fit_profit_budget(r_levels: list[float], risk_usd: float, day_pnl: float) -> list[float]:
    """Tüm TP'ler dolsa bile günlük kâr +3.000$'ı aşmasın: önce TP3, sonra TP2 daraltılır."""
    s1, s2, s3 = E8["tp_split"]
    r1, r2, r3 = r_levels
    budget = E8["daily_profit_close"] - day_pnl
    def mp(a, b, c): return risk_usd * (s1 * a + s2 * b + s3 * c)  # noqa: E704
    while mp(r1, r2, r3) > budget and r3 > r2:
        r3 = max(r2, r3 - 0.1)
    while mp(r1, r2, r3) > budget and r2 > r1:
        r2 = max(r1, r2 - 0.1)
        r3 = r2
    return [round(r1, 2), round(r2, 2), round(r3, 2)]


async def analyse(client: HyperliquidClient, mk: Market, acc: risk.AccountState,
                  prior: dict[str, float] | None = None, news: NewsCalendar | None = None) -> Analysis:
    now_ms = int(time.time() * 1000)
    m15, h1, h4, ctx = await asyncio.gather(
        client.candles(mk.coin, "15m", 3000), client.candles(mk.coin, "1h", 600),
        client.candles(mk.coin, "4h", 400), client.asset_ctx(mk.coin))
    m15, h1, h4 = m15.closed(now_ms, "15m"), h1.closed(now_ms, "1h"), h4.closed(now_ms, "4h")
    if len(m15) < 300:
        raise RuntimeError(f"{mk.key}: yetersiz 15m veri ({len(m15)})")
    f15, f1, f4 = build(m15), build(h1), build(h4)
    sw = liquidity.sweep(m15)
    ev = qengine.evidence(f15, sw[0])
    dirs = {"15m": f15.direction(), "1h": f1.direction(), "4h": f4.direction()}
    qs = qengine.superpose(ev, dirs, prior)
    atr15 = float(f15.atr[-1])
    price = ctx.mark if ctx and ctx.mark else float(m15.c[-1])
    levels = liquidity.collect(h1, h4, m15, atr15)
    above = [lv for lv in levels if lv.price > price][:4]
    below = [lv for lv in reversed(levels) if lv.price < price][:4]
    setups: list[Setup] = []
    sess = risk.session_now()
    blocking_news = news.blocking() if news else None
    live = float(m15.v[-8:].sum()) > 0 and float(m15.h[-8:].max() - m15.l[-8:].min()) > 0
    for s, e in ev.items():
        if not live or not e.trigger or s == "YATAY":
            continue
        d = qengine.STATE_DIR[s]
        entry = float(m15.c[-1])
        stop = float(e.stop_ref - d * 0.2 * atr15)
        dist = abs(entry - stop)
        if dist < atr15:
            stop = entry - d * atr15
            dist = atr15
        if dist > 4 * atr15 or (stop - entry) * d >= 0:
            continue
        tgt = liquidity.targets(levels, entry, dist, d, E8["tp1_min_r"])
        r_lv = [round(abs(p - entry) / dist, 2) for p, _ in tgt]
        tier = risk.tier_for(acc.equity)
        r_lv = _fit_profit_budget(r_lv, tier.risk_per_trade, acc.day_pnl)
        tps = [entry + d * r * dist for r in r_lv]
        tags = [t for _, t in tgt]
        cost_r = 2 * COST_PER_SIDE * entry / dist
        sim = qengine.analog_universes(f15, d, dist / atr15, tuple(r_lv), cost_r=cost_r)
        align = sum(1 for tf in ("1h", "4h") if dirs[tf] * d >= 0.15)
        vwap_ok = (entry - float(f15.vwap[-1])) * d > 0
        volz_ok = float(f15.vol_z[-1]) >= VOLZ_MIN
        grade = _grade(qs.probs[s], sim, align, vwap_ok, volz_ok, sess in ("Londra", "New York"), blocking_news)
        checks = {"htf": align == 2, "vwap": vwap_ok, "volz": volz_ok}
        sz = ctx.sz_decimals if ctx else 3
        lot, real_risk, lev = risk.lot_size(tier.risk_per_trade, entry, stop, sz, acc.equity)
        s1, s2, s3 = E8["tp_split"]
        max_profit = real_risk * (s1 * r_lv[0] + s2 * r_lv[1] + s3 * r_lv[2])
        g = risk.gate(acc, grade, real_risk, max_profit)
        reasons = list(g.reasons)
        if acc.day_pnl + max_profit > E8["daily_profit_close"] + 1:
            reasons.append("Kâr bütçesi yetmiyor: TP'ler 1,5R'ye daraltılsa bile günlük +3.000$ aşılır.")
        if blocking_news:
            reasons.append(f"Haber penceresi: {blocking_news}")
        if sess not in ("Londra", "New York"):
            g.warnings.append("Seans dışı (Londra 07–11 / NY 12:30–17 UTC).")
        setups.append(Setup(
            market=mk.key, state=s, direction=d, grade=grade, entry=entry, stop=stop, tps=tps, tp_tags=tags,
            r_levels=r_lv, prob=qs.probs[s], ev_r=sim.ev_r if sim else None, p_tp1=sim.p_tp1 if sim else None,
            samples=sim.samples if sim else 0, lot=lot, lots=risk.split_lots(lot, sz), risk_usd=real_risk,
            leverage=lev, max_profit=max_profit, allowed=not reasons, reasons=reasons, warnings=g.warnings,
            session=sess, htf={"1h": dirs["1h"], "4h": dirs["4h"]}, bar_time=int(m15.t[-1]), checks=checks,
        ))
    setups.sort(key=lambda x: ({"A+": 0, "A": 1, "B": 2}[x.grade], -(x.ev_r or 0)))
    day_ago = m15.c[-97] if len(m15) > 97 else m15.c[0]
    return Analysis(
        market=mk, price=price, ctx=ctx, f15=f15.last, f1h=f1.last, f4h=f4.last, dirs=dirs, qstate=qs,
        levels_above=above, levels_below=below,
        break_up=float(m15.h[-24:].max()), break_down=float(m15.l[-24:].min()),
        sweep=sw, setups=setups, bar_time=int(m15.t[-1]),
        change_24h=(price / day_ago - 1) * 100 if day_ago else 0.0,
    )


async def analyse_all(client: HyperliquidClient, acc: risk.AccountState, priors: dict[str, dict[str, float]],
                      news: NewsCalendar | None = None) -> dict[str, Analysis | Exception]:
    keys = list(MARKETS)
    res = await asyncio.gather(*(analyse(client, MARKETS[k], acc, priors.get(k), news) for k in keys),
                               return_exceptions=True)
    return dict(zip(keys, res))


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


__all__ = ["Analysis", "Setup", "analyse", "analyse_all", "Candles", "FeatureSet"]
