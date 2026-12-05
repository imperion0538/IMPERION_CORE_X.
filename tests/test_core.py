import asyncio
import time

import numpy as np
import pytest

from quantum import learning, liquidity, qengine, report, risk
from quantum.data import Candles
from quantum.engine import _num
from quantum.features import build
from quantum.storage import Store
from quantum.strategy import Setup, _fit_profit_budget


def synth(n=1200, seed=1, drift=0.0):
    rng = np.random.default_rng(seed)
    c = 100 + np.cumsum(rng.normal(drift, 0.5, n))
    o = np.concatenate(([c[0]], c[:-1]))
    h = np.maximum(o, c) + rng.random(n) * 0.3
    lo = np.minimum(o, c) - rng.random(n) * 0.3
    t = np.arange(n, dtype=np.int64) * 900_000 + 1_700_000_000_000
    return Candles(t, o, h, lo, c, rng.random(n) * 100 + 50)


def test_features_ranges():
    f = build(synth())
    assert 0 <= f.heat.min() and f.heat.max() <= 100
    assert -100 <= f.cto.min() and f.cto.max() <= 100
    assert (f.atr > 0).all()
    assert -1 <= f.direction() <= 1


def test_uptrend_direction_positive():
    f = build(synth(drift=0.3))
    assert f.direction() > 0.3


def test_evidence_and_superposition_normalised():
    f = build(synth())
    ev = qengine.evidence(f)
    assert set(ev) == set(qengine.STATES)
    qs = qengine.superpose(ev, {"15m": 0.0, "1h": 0.8, "4h": 0.8})
    assert abs(sum(qs.probs.values()) + qs.vacuum - 1) < 1e-9


def test_interference_constructive_vs_destructive():
    ev = {s: qengine.Evidence(0.0, False) for s in qengine.STATES}
    ev["TREND_L"] = qengine.Evidence(0.8, True)
    up = qengine.superpose(ev, {"1h": 0.9, "4h": 0.9})
    down = qengine.superpose(ev, {"1h": -0.9, "4h": -0.9})
    assert up.probs["TREND_L"] > 0.5
    assert down.probs["TREND_L"] < 0.05


def test_simulate_trade_paths():
    # long, giriş 100, 1R = 1. Önce TP1 (1.5), sonra TP2 (2.5), sonra TP3 (3.5)
    h = np.array([101.6, 102.6, 103.6])
    lo = np.array([99.5, 101.0, 102.0])
    r, tp1, st, done = qengine.simulate_trade(h, lo, h, 100, 1, 1, (1.5, 2.5, 3.5))
    assert done and tp1 and not st
    assert r == pytest.approx(0.5 * 1.5 + 0.4 * 2.5 + 0.1 * 3.5)
    # doğrudan stop
    r, tp1, st, done = qengine.simulate_trade(np.array([100.5]), np.array([98.9]), np.array([99]), 100, 1, 1,
                                              (1.5, 2.5, 3.5))
    assert r == -1 and st and done
    # TP1 sonrası stop girişe → kalan 0R
    r, *_ = qengine.simulate_trade(np.array([101.6, 100.2]), np.array([100.1, 99.9]), np.array([101, 100]),
                                   100, 1, 1, (1.5, 2.5, 3.5))
    assert r == pytest.approx(0.75)
    # short simetrisi
    r, *_ = qengine.simulate_trade(np.array([100.2]), np.array([98.4]), np.array([98.5]), 100, 1, -1,
                                   (1.5, 2.5, 3.5))
    assert r == pytest.approx(0.75 + 0.5 * 1.5)  # kalan %50 kapanışta 1.5R


def test_analog_universes_runs():
    f = build(synth(3000))
    sim = qengine.analog_universes(f, 1, 1.5, (1.5, 2.5, 3.5))
    assert sim and sim.samples >= 30 and 0 <= sim.p_tp1 <= 1


def test_targets_respect_tp1_min():
    lv = [liquidity.Level(101, "yakın"), liquidity.Level(103, "PDH"), liquidity.Level(108, "4S")]
    tps = liquidity.targets(lv, 100, 1.0, 1)
    rs = [p - 100 for p, _ in tps]
    assert rs[0] >= 1.5 and rs[1] >= rs[0] + 0.5 and rs[2] >= rs[1] + 0.5
    assert tps[1][1] == "PDH" or tps[0][1] == "PDH"


def test_risk_tiers():
    assert risk.tier_for(201000).risk_per_trade == 750
    assert risk.tier_for(196262).risk_per_trade == 500
    assert risk.tier_for(186000).a_plus_only
    assert risk.tier_for(184000).halted


def test_gate_blocks_daily_loss():
    acc = risk.AccountState(equity=196262, day_start_balance=200420, day_pnl=-4158)
    g = risk.gate(acc, "A+", 500, 1000)
    assert not g.allowed and any("−2.500" in r for r in g.reasons)


def test_gate_allows_clean_day():
    acc = risk.AccountState(equity=201000, day_start_balance=201000)
    assert risk.gate(acc, "A", 750, 1500).allowed


def test_lot_size_and_leverage_cap():
    qty, real, lev = risk.lot_size(500, 45000, 44500, 5, 196000)
    assert qty == pytest.approx(1.0) and real == pytest.approx(500)
    qty, real, lev = risk.lot_size(500, 45000, 44990, 5, 196000)  # çok dar stop → kaldıraç sınırı
    assert lev <= 5.0001
    assert sum(risk.split_lots(1.0, 5)) == pytest.approx(1.0)


def test_profit_budget():
    r = _fit_profit_budget([1.5, 3.0, 5.0], 750, 2000)  # bütçe 1000$
    assert r[0] == 1.5 and r[1] >= r[0] and r[2] >= r[1]


def test_num_parsing():
    assert _num("196262") == 196262
    assert _num("196.262") == 196262
    assert _num("-1.200,50") == -1200.5
    assert _num("+850") == 850
    assert _num("1.5") == 1.5


def _setup(**kw):
    base = dict(market="BTC", state="TREND_L", direction=1, grade="A", entry=100.0, stop=99.0,
                tps=[101.5, 102.5, 103.5], tp_tags=["a", "b", "c"], r_levels=[1.5, 2.5, 3.5], prob=0.5,
                ev_r=0.3, p_tp1=0.5, samples=80, lot=1.0, lots=[0.5, 0.4, 0.1], risk_usd=1.0, leverage=1.0,
                max_profit=2.1, allowed=True, reasons=[], warnings=[], session="Londra",
                htf={"1h": 0.5, "4h": 0.5}, bar_time=1_700_000_000_000)
    base.update(kw)
    return Setup(**base)


def test_report_messages_render():
    s = _setup(reasons=["test <engel>"])
    msg = report.setup_msg(s)
    assert "A LONG" in msg and "&lt;engel&gt;" in msg
    assert "E8" in report.RULES_MSG
    acc = risk.AccountState(equity=196262, day_start_balance=200420, day_pnl=-4158)
    assert "−$2.500" in report.account_msg(acc)


class FakeClient:
    def __init__(self, cd):
        self.cd = cd

    async def candles(self, coin, interval, bars):
        return self.cd


def test_learning_record_resolve_and_priors(tmp_path):
    store = Store(str(tmp_path / "t.db"))
    now = int(time.time() * 1000)
    bt = (now - 20 * 3_600_000) // 900_000 * 900_000
    s = _setup(bar_time=bt)
    assert learning.record(store, s, alerted=True)
    assert not learning.record(store, s, alerted=True)
    # 5m yollar: giriş dolar, TP'ler sırayla gelir
    n = 30
    t = np.array([bt + 900_000 + i * 300_000 for i in range(n)], dtype=np.int64)
    c = np.linspace(100, 104, n)
    cd = Candles(t, c, c + 0.2, c - 0.2, c, np.ones(n))
    closed = asyncio.run(learning.resolve_open(store, FakeClient(cd)))
    assert closed and closed[0]["outcome_r"] > 2
    pr = learning.priors(store)
    assert pr["BTC"]["TREND_L"] > 1.0
    st = learning.stats(store)
    assert st["all"]["n"] == 1 and st["alerted"]["n"] == 1


def test_storage_kv(tmp_path):
    store = Store(str(tmp_path / "kv.db"))
    store.set("a", {"x": 1})
    store.set("a", {"x": 2})
    assert store.get("a") == {"x": 2}
    assert store.get("yok", 5) == 5


def test_account_commands(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", str(tmp_path / "e.db"))
    import importlib

    import quantum.config as cfg
    importlib.reload(cfg)
    import quantum.engine as eng
    importlib.reload(eng)
    e = eng.Engine()
    asyncio.run(e.handle("equity", ["196.262"]))
    asyncio.run(e.handle("pnl", ["-4158"]))
    assert e.acc.equity == 196262 and e.acc.day_start_balance == 200420 and e.acc.day_pnl == -4158
    asyncio.run(e.handle("islem", ["-100"]))
    assert e.acc.trades_today == 1 and e.acc.losses_in_row == 1 and e.acc.equity == 196162
    msg = asyncio.run(e.handle("kurallar", []))
    assert "TP1" in msg
    asyncio.run(e.client.close())


def test_vwap_and_volume_z():
    from quantum.features import rolling_vwap, volume_z
    cd = synth(200)
    vw = rolling_vwap(cd)
    tp = (cd.h + cd.l + cd.c) / 3
    i = 120
    exp = (tp[i - 47:i + 1] * cd.v[i - 47:i + 1]).sum() / cd.v[i - 47:i + 1].sum()
    assert vw[i] == pytest.approx(exp)
    v = np.ones(50)
    v[-1] = 10
    z = volume_z(v)
    assert z[-1] > 3 and z[20] == 0


def test_entropy_bounds():
    ev = {s: qengine.Evidence(0.0, False) for s in qengine.STATES}
    ev["TREND_L"] = qengine.Evidence(1.0, True)
    sharp = qengine.superpose(ev, {"1h": 0.9, "4h": 0.9})
    mixed_ev = {s: qengine.Evidence(0.5, False) for s in qengine.STATES}
    mixed = qengine.superpose(mixed_ev, {"1h": 0.0, "4h": 0.0})
    assert 0 <= sharp.entropy < mixed.entropy <= 1.0 + 1e-9


def test_grade_requires_all_filters():
    from quantum.strategy import _grade
    sim = qengine.TradeSim(ev_r=0.3, p_tp1=0.5, p_stop=0.4, samples=80, dist=[])
    assert _grade(0.5, sim, 2, True, True, True, None) == "A+"
    assert _grade(0.5, sim, 2, True, True, False, None) == "A"
    assert _grade(0.5, sim, 2, False, True, True, None) == "B"
    assert _grade(0.5, sim, 2, True, False, True, None) == "B"
    assert _grade(0.5, sim, 1, True, True, True, None) == "B"
    assert _grade(0.5, sim, 2, True, True, True, "CPI") == "B"


def test_dry_run_never_sends():
    from quantum.telegram import Telegram
    tg = Telegram("token", "123", dry_run=True)
    assert not tg.enabled
    assert asyncio.run(tg.send("test")) is False
    asyncio.run(tg.close())


def test_backtest_sub_slices():
    from quantum.backtest import _sub
    cd = synth(50)
    assert len(_sub(cd, 10)) == 10 and len(_sub(cd, 5, 15)) == 10 and _sub(cd, 5, 15).t[0] == cd.t[5]
