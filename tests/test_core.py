import asyncio
import time

import numpy as np
import pytest

from quantum import learning, liquidity, qengine, report
from quantum.data import Candles, _from_rows, resample
from quantum.features import build
from quantum.storage import Store
from quantum.strategy import Setup, _grade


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
    assert build(synth(drift=0.3)).direction() > 0.3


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


def test_entropy_bounds():
    ev = {s: qengine.Evidence(0.0, False) for s in qengine.STATES}
    ev["TREND_L"] = qengine.Evidence(1.0, True)
    sharp = qengine.superpose(ev, {"1h": 0.9, "4h": 0.9})
    mixed = qengine.superpose({s: qengine.Evidence(0.5, False) for s in qengine.STATES}, {"1h": 0.0, "4h": 0.0})
    assert 0 <= sharp.entropy < mixed.entropy <= 1.0 + 1e-9


def test_simulate_trade_paths():
    h = np.array([101.6, 102.6, 103.6])
    lo = np.array([99.5, 101.0, 102.0])
    r, tp1, st, done = qengine.simulate_trade(h, lo, h, 100, 1, 1, (1.5, 2.5, 3.5))
    assert done and tp1 and not st
    assert r == pytest.approx(0.5 * 1.5 + 0.4 * 2.5 + 0.1 * 3.5)
    r, tp1, st, done = qengine.simulate_trade(np.array([100.5]), np.array([98.9]), np.array([99]), 100, 1, 1,
                                              (1.5, 2.5, 3.5))
    assert r == -1 and st and done
    r, *_ = qengine.simulate_trade(np.array([101.6, 100.2]), np.array([100.1, 99.9]), np.array([101, 100]),
                                   100, 1, 1, (1.5, 2.5, 3.5))
    assert r == pytest.approx(0.75)
    r, *_ = qengine.simulate_trade(np.array([100.2]), np.array([98.4]), np.array([98.5]), 100, 1, -1,
                                   (1.5, 2.5, 3.5))
    assert r == pytest.approx(0.75 + 0.5 * 1.5)


def test_analog_universes_runs():
    sim = qengine.analog_universes(build(synth(3000)), 1, 1.5, (1.5, 2.5, 3.5))
    assert sim and sim.samples >= 30 and 0 <= sim.p_tp1 <= 1


def test_targets_respect_tp1_min():
    lv = [liquidity.Level(101, "yakın"), liquidity.Level(103, "PDH"), liquidity.Level(108, "4S")]
    tps = liquidity.targets(lv, 100, 1.0, 1)
    rs = [p - 100 for p, _ in tps]
    assert rs[0] >= 1.5 and rs[1] >= rs[0] + 0.5 and rs[2] >= rs[1] + 0.5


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


def test_grade_requires_all_filters():
    sim = qengine.TradeSim(ev_r=0.3, p_tp1=0.5, p_stop=0.4, samples=80, dist=[])
    assert _grade(0.5, sim, 2, True, True, True, None) == "A+"
    assert _grade(0.5, sim, 2, True, True, False, None) == "A"
    assert _grade(0.5, sim, 2, False, True, True, None) == "B"
    assert _grade(0.5, sim, 2, True, False, True, None) == "B"
    assert _grade(0.5, sim, 1, True, True, True, None) == "B"
    assert _grade(0.5, sim, 2, True, True, True, "CPI") == "B"


def test_rows_and_resample():
    hour = 3_600_000
    rows = [(i * hour, 10 + i, 11 + i, 9 + i, 10.5 + i, 1.0) for i in range(8)]
    rows.append(rows[3])  # tekrar eden satır
    cd = _from_rows(list(reversed(rows)))
    assert len(cd) == 8 and (np.diff(cd.t) > 0).all()
    h4 = resample(cd, "4h")
    assert len(h4) == 2
    assert h4.o[0] == 10 and h4.c[0] == 13.5 and h4.h[0] == 14 and h4.l[0] == 9 and h4.v[0] == 4


def test_no_account_or_broker_coupling():
    import pathlib
    src = "\n".join(p.read_text() for p in pathlib.Path("quantum").glob("*.py"))
    for word in ("E8", "e8_", "equity", "xyz:"):
        assert word.lower() not in src.lower(), word


def _setup(**kw):
    base = dict(market="BTC", state="TREND_L", direction=1, grade="A", entry=100.0, stop=99.0,
                tps=[101.5, 102.5, 103.5], tp_tags=["a", "b", "<c>"], r_levels=[1.5, 2.5, 3.5], prob=0.5,
                ev_r=0.3, p_tp1=0.5, samples=80, stop_pct=1.0, session="Londra",
                htf={"1h": 0.5, "4h": 0.5}, warnings=["dikkat <x>"], bar_time=1_700_000_000_000,
                checks={"htf": True, "vwap": True, "volz": False})
    base.update(kw)
    return Setup(**base)


def test_report_messages_render():
    msg = report.setup_msg(_setup())
    assert "A LONG" in msg and "&lt;c&gt;" in msg and "&lt;x&gt;" in msg and "❌ Hacim" in msg
    assert "/analiz" in report.HELP_MSG


class FakeData:
    def __init__(self, cd):
        self.cd = cd

    async def candles(self, market, interval, bars):
        return self.cd


def test_learning_record_resolve_and_priors(tmp_path):
    store = Store(str(tmp_path / "t.db"))
    now = int(time.time() * 1000)
    bt = (now - 20 * 3_600_000) // 900_000 * 900_000
    s = _setup(bar_time=bt)
    assert learning.record(store, s, alerted=True)
    assert not learning.record(store, s, alerted=True)
    n = 30
    t = np.array([bt + 900_000 + i * 300_000 for i in range(n)], dtype=np.int64)
    c = np.linspace(100, 104, n)
    cd = Candles(t, c, c + 0.2, c - 0.2, c, np.ones(n))
    closed = asyncio.run(learning.resolve_open(store, FakeData(cd)))
    assert closed and closed[0]["outcome_r"] > 2
    assert learning.priors(store)["BTC"]["TREND_L"] > 1.0
    st = learning.stats(store)
    assert st["all"]["n"] == 1 and st["alerted"]["n"] == 1


def test_storage_kv(tmp_path):
    store = Store(str(tmp_path / "kv.db"))
    store.set("a", {"x": 1})
    store.set("a", {"x": 2})
    assert store.get("a") == {"x": 2}
    assert store.get("yok", 5) == 5


def test_dry_run_never_sends():
    from quantum.telegram import Telegram
    tg = Telegram("token", "123", dry_run=True)
    assert not tg.enabled
    assert asyncio.run(tg.send("test")) is False
    asyncio.run(tg.close())


def test_engine_commands(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", str(tmp_path / "e.db"))
    import importlib

    import quantum.config as cfg
    importlib.reload(cfg)
    import quantum.engine as eng
    importlib.reload(eng)
    e = eng.Engine()
    assert "/analiz" in asyncio.run(e.handle("yardim", []))
    assert "kapalı" in asyncio.run(e.handle("sessiz", []))
    assert e.alerts_on is False
    assert "Bilinmeyen" in asyncio.run(e.handle("equity", ["1"]))
    asyncio.run(e.data.close())


def test_backtest_sub_slices():
    from quantum.backtest import _sub
    cd = synth(50)
    assert len(_sub(cd, 10)) == 10 and len(_sub(cd, 5, 15)) == 10 and _sub(cd, 5, 15).t[0] == cd.t[5]


def _cd(t, c, v=None):
    c = np.asarray(c, dtype=float)
    return Candles(np.asarray(t, dtype=np.int64), c, c + 1, c - 1, c, np.ones(len(c)) if v is None else np.asarray(v, float))


def test_combine_median_basis_and_outliers():
    from quantum.data import combine
    t = np.arange(40) * 900_000
    base = 100 + np.arange(40, dtype=float)
    a = _cd(t, base)
    b = _cd(t, base * 1.001)          # USDT baz farkı → ölçeklenir
    c = _cd(t, base.copy())
    c.c[-1] = c.o[-1] = base[-1] * 1.05  # sapan son mum → atılır
    d = _cd(t, base * 0.99, v=np.r_[np.ones(39), 0])  # son mumda hacim 0 → bayat, atılır
    out, info = combine([("a", a), ("b", b), ("c", c), ("d", d)])
    assert len(out) == 40 and out.c[-1] == pytest.approx(base[-1], rel=1e-6)
    assert not info["c"]["used"][-1] and not info["d"]["used"][-1] and info["b"]["used"][-1]
    assert info["b"]["scale"] == pytest.approx(1 / 1.001)
    assert (out.h >= out.c).all() and (out.l <= out.c).all()


def test_combine_partial_history_and_volume_norm():
    from quantum.data import combine
    t = np.arange(30) * 900_000
    a = _cd(t, np.full(30, 50.0), v=np.full(30, 1000.0))
    b = _cd(t[20:], np.full(10, 50.0), v=np.full(10, 3.0))
    out, _ = combine([("a", a), ("b", b)])
    assert len(out) == 30 and np.allclose(out.v, 1.0)  # farklı birimli hacimler aynı ölçeğe gelir


def test_cme_hours():
    from datetime import datetime, timezone
    from quantum.data import cme_open
    ms = lambda *a: int(datetime(*a, tzinfo=timezone.utc).timestamp() * 1000)  # noqa: E731
    assert not cme_open(ms(2026, 12, 5, 12))      # cumartesi
    assert not cme_open(ms(2026, 12, 6, 22))      # pazar 17:00 NY — henüz kapalı
    assert cme_open(ms(2026, 12, 6, 23, 15))      # pazar 18:15 NY
    assert not cme_open(ms(2026, 12, 8, 22, 30))  # salı 17:30 NY günlük ara
    assert cme_open(ms(2026, 12, 8, 15))
    assert not cme_open(ms(2026, 12, 4, 22, 15))  # cuma 17:15 NY kapanış sonrası


def test_markets_have_unique_feeds():
    from quantum.config import MARKETS
    from quantum.venues import FETCHERS
    for mk in MARKETS.values():
        names = [f.name for f in mk.feeds]
        assert len(names) == len(set(names)) and not mk.feeds[0].backup
        assert all((f.venue, f.kind) in FETCHERS for f in mk.feeds)


def test_trend_compute():
    from quantum.trend import compute
    up = 100 * np.exp(np.linspace(0, 0.8, 300) + np.random.default_rng(1).normal(0, 0.01, 300))
    st = compute("BTC", [f"d{i}" for i in range(300)], up)
    assert st.signal == 1.0 and 0 < st.exposure <= 1.5 and st.label == "GÜÇLÜ YUKARI"
    dn = compute("GOLD", [f"d{i}" for i in range(300)], up[::-1])
    assert dn.signal == -1.0 and dn.exposure == 0.0
    assert compute("BTC", ["d"] * 50, up[:50]) is None


def _noise_candles(days=16, breakout_last=True):
    """NY seansı 15 dk mumlar: her gün 09:30–16:00, son gün güçlü yükseliş."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    t, o, h, l, c = [], [], [], [], []
    p = 100.0
    rng = np.random.default_rng(3)
    for dd in range(days):
        start = datetime(2026, 11, 2, 9, 30, tzinfo=ny) + timedelta(days=dd)
        for k in range(26):
            step = 0.35 if (breakout_last and dd == days - 1) else rng.normal(0, 0.15)
            op = p
            p = p + step
            t.append(int((start + timedelta(minutes=15 * k)).timestamp() * 1000))
            o.append(op)
            c.append(p)
            h.append(max(op, p) + 0.05)
            l.append(min(op, p) - 0.05)
    a = lambda x: np.array(x, dtype=float)  # noqa: E731
    return Candles(np.array(t, dtype=np.int64), a(o), a(h), a(l), a(c), np.ones(len(t)))


def test_noise_area_breakout_goes_long_and_paper_logs(tmp_path):
    from quantum.noise import evaluate
    from quantum.paper import PaperBook
    cd = _noise_candles()
    mid = int(cd.t[-10]) + 15 * 60_000  # son günün ortası
    day = evaluate("BTC", Candles(*(x[:-9] for x in (cd.t, cd.o, cd.h, cd.l, cd.c, cd.v))), mid)
    assert day.ready and day.in_session and day.position == 1 and day.price > day.upper
    book = PaperBook(Store(str(tmp_path / "p.db")))
    msgs = book.update(day)
    assert msgs and "LONG" in msgs[0]
    end = int(cd.t[-1]) + 20 * 60_000  # 16:05 NY → seans bitti, pozisyon kapanır
    day2 = evaluate("BTC", cd, end)
    assert not day2.in_session and day2.position == 0 and day2.trades
    msgs = book.update(day2)
    assert msgs and "KAPAT" in msgs[0] and "net" in msgs[0]
    st = book.stats()
    assert st["BTC"]["n"] == 1 and st["BTC"]["gross"] > 0 and st["BTC"]["net"] < st["BTC"]["gross"]


def test_noise_not_ready_without_history():
    from quantum.noise import evaluate
    cd = _noise_candles(days=5)
    day = evaluate("ETH", cd, int(cd.t[-5]) + 15 * 60_000)
    assert not day.ready and day.position == 0


def _london_day(hi_break_bar=3, stop_after=None, lo_break=False):
    """Londra 08:00–16:30 15 dk mumlar: aralık 100–101, sonra kırılım."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    lon = ZoneInfo("Europe/London")
    start = datetime(2026, 11, 4, 8, 0, tzinfo=lon)  # çarşamba
    t, o, h, l, c = [], [], [], [], []
    for k in range(34):
        if k == 0:
            op, hi_, lo_, cl = 100.5, 101.0, 100.0, 100.5
        elif k < hi_break_bar:
            op, hi_, lo_, cl = 100.5, 100.9, 100.2, 100.5
        elif k == hi_break_bar:
            op, hi_, lo_, cl = (100.5, 100.6, 99.5, 99.6) if lo_break else (100.5, 101.6, 100.4, 101.5)
        elif stop_after is not None and k == stop_after:
            op, hi_, lo_, cl = 101.0, 101.2, 99.8, 99.9
        else:
            op = c[-1]
            cl = op + (-0.1 if lo_break else 0.1)
            hi_, lo_ = max(op, cl) + 0.05, min(op, cl) - 0.05
        t.append(int((start + timedelta(minutes=15 * k)).timestamp() * 1000))
        o.append(op); h.append(hi_); l.append(lo_); c.append(cl)
    a = lambda x: np.array(x, dtype=float)  # noqa: E731
    return Candles(np.array(t, dtype=np.int64), a(o), a(h), a(l), a(c), np.ones(len(t)))


def test_orb_london_long_runs_to_close():
    from quantum.daytrade import orb_evaluate
    cd = _london_day()
    o = orb_evaluate("BTC", cd, int(cd.t[1]) + 15 * 60_000)
    assert o.status == "emir" and o.hi == 101.0 and o.lo == 100.0
    o = orb_evaluate("BTC", cd, int(cd.t[3]) + 15 * 60_000)
    assert o.status == "aktif" and o.direction == 1 and o.entry == 101.0 and o.stop == 100.0
    o = orb_evaluate("BTC", cd, int(cd.t[-1]) + 15 * 60_000)
    assert o.status == "kapandi" and o.r > 1


def test_orb_stop_and_short():
    from quantum.daytrade import orb_evaluate
    cd = _london_day(stop_after=6)
    o = orb_evaluate("BTC", cd, int(cd.t[-1]) + 15 * 60_000)
    assert o.status == "stop" and o.r == -1.0
    cd = _london_day(lo_break=True)
    o = orb_evaluate("BTC", cd, int(cd.t[-1]) + 15 * 60_000)
    assert o.direction == -1 and o.entry == 100.0 and o.stop == 101.0


def test_funding_rank_and_signal():
    from quantum.daytrade import funding_progress, funding_rank, funding_signal
    hours = np.arange(800, dtype=np.int64) * 3_600_000
    rates = np.full(800, 0.00001)
    rates[-30:] = 0.001                                   # son saatlerde aşırı yüksek fonlama
    assert funding_rank(hours, rates, int(hours[-1]) + 3_600_000 * 2) > 0.95
    n = 40 * 4
    t = int(hours[-1]) + 3_600_000 * 2 - (n - 1) * 900_000 + np.arange(n, dtype=np.int64) * 900_000
    c = np.full(n, 100.0)
    cd = Candles(t, c, c + 0.5, c - 0.5, c, np.ones(n))
    sig = funding_signal(cd, n - 1, hours, rates)
    assert sig["direction"] == -1 and sig["stop"] > sig["entry"] > sig["target"]
    t2 = np.r_[t, t[-1] + 900_000]
    c2 = np.r_[c, 100.0]
    cd2 = Candles(t2, c2, np.r_[c + 0.5, sig["stop"] + 1], np.r_[c - 0.5, 99.0], c2, np.ones(n + 1))
    res = funding_progress(sig, cd2, int(t2[-1]) + 900_000)
    assert res["why"] == "stop" and res["r"] == -1.0


def test_signal_ledger_and_daytrade_message(tmp_path):
    from quantum.daytrade import orb_evaluate
    from quantum.paper import SignalLedger, cost_label
    assert cost_label(0.0001) == "%0,01/yön" and cost_label(0.0005) == "%0,05/yön"
    led = SignalLedger(Store(str(tmp_path / "s.db")), cost=0.0001)
    net = led.record("x", "Londra kırılımı", "BTC", 1, 0, 101.0, 100.0, 103.0, 2.0)
    assert 1.9 < net < 2.0 and led.stats()["Londra kırılımı BTC"]["n"] == 1
    cd = _london_day()
    o = orb_evaluate("BTC", cd, int(cd.t[3]) + 15 * 60_000)
    for m in (report.orb_plan_msg(o), report.orb_entry_msg(o)):
        assert "LONDRA" in m
    msg = report.daytrade_msg({}, {"BTC": o}, {"BTC": {"rank": 0.97, "open": None}}, {}, {"BTC": {"n": 0}},
                              led.stats(30), led.stats())
    assert "SHORT bölgesi" in msg and "Londra kırılımı BTC" in msg


def test_telegram_chunks_preserve_long_lines():
    from quantum.telegram import chunks

    message = "başlık\n" + "a" * 50 + "\nson"
    parts = chunks(message, limit=20)
    assert all(0 < len(part) <= 20 for part in parts)
    assert "".join(parts) == message


def test_combine_rejects_invalid_ohlcv():
    from quantum.data import combine

    primary = _cd([1000, 2000, 3000], [90, 95, 99])
    primary.o[0] = np.nan
    primary.h[1] = np.inf
    primary.v[2] = np.inf
    backup = _cd([1000, 2000, 3000], [100, 101, 102])

    result, info = combine([("primary", primary), ("backup", backup)])
    np.testing.assert_array_equal(result.c, backup.c)
    assert not info["primary"]["used"].any()
    assert np.isfinite(result.v).all()


def test_negative_setups_limit_rejected():
    from fastapi.testclient import TestClient
    from quantum.app import app

    client = TestClient(app)
    assert client.get("/api/setups", params={"limit": -1}).status_code == 422
