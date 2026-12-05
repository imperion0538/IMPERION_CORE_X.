"""Öğrenme katmanı: her kurulum (gönderilmeyen B'ler dahil) kaydedilir, sonucu gerçek fiyatla
çözülür, model/piyasa bazında Bayesçi öncüller güncellenir. Strateji böylece kendini geliştirir."""
from __future__ import annotations

import json
import math
import time

import numpy as np

from .config import MARKETS
from .data import MarketData
from .qengine import STATES, simulate_trade
from .storage import Store
from .strategy import Setup

FILL_WINDOW_MS = 2 * 3_600_000      # limit giriş 2 saat içinde dolmazsa iptal
HORIZON_MS = 12 * 3_600_000         # gün içi: 12 saat sonra kalan kapatılır


def setup_id(s: Setup) -> str:
    return f"{s.market}:{s.state}:{s.bar_time}"


def record(store: Store, s: Setup, alerted: bool) -> bool:
    """Yeni kurulumu kaydet. Daha önce kaydedildiyse False."""
    sid = setup_id(s)
    if store.query("SELECT id FROM setups WHERE id = ?", (sid,)):
        return False
    store.exec(
        "INSERT INTO setups (id, created, bar_time, market, state, direction, grade, entry, stop, tp1, tp2, tp3,"
        " prob, ev_r, p_tp1, alerted, status, payload) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (sid, s.created, s.bar_time, s.market, s.state, s.direction, s.grade, s.entry, s.stop,
         s.tps[0], s.tps[1], s.tps[2], s.prob, s.ev_r, s.p_tp1, int(alerted), "BEKLIYOR",
         json.dumps(s.to_dict(), default=float)))
    return True


def recently_alerted(store: Store, market: str, direction: int, within_s: int = 7200) -> bool:
    rows = store.query("SELECT created FROM setups WHERE market = ? AND direction = ? AND alerted = 1 "
                       "ORDER BY created DESC LIMIT 1", (market, direction))
    return bool(rows) and time.time() - rows[0]["created"] < within_s


async def resolve_open(store: Store, client: MarketData) -> list[dict]:
    """Bekleyen/açık kurulumları 5m mumlarla çöz. Kapananları döndür."""
    rows = store.query("SELECT * FROM setups WHERE status IN ('BEKLIYOR', 'ACIK')")
    if not rows:
        return []
    now = int(time.time() * 1000)
    closed: list[dict] = []
    by_market: dict[str, list[dict]] = {}
    for r in rows:
        by_market.setdefault(r["market"], []).append(r)
    for mk, items in by_market.items():
        if mk not in MARKETS:
            continue
        stale = [r for r in items if now - int(r["bar_time"]) > 3 * 86_400_000]
        for r in stale:  # servis uzun süre kapalı kaldıysa çözülemeyen kayıtlar
            store.exec("UPDATE setups SET status = 'VERI_YOK', closed = ? WHERE id = ?", (time.time(), r["id"]))
        items = [r for r in items if r not in stale]
        if not items:
            continue
        oldest = min(int(r["bar_time"]) for r in items)
        bars = int((now - oldest) / 300_000) + 5
        cd = await client.candles(mk, "5m", min(bars, 900))
        cd = cd.closed(now, "5m")
        for r in items:
            start = int(r["bar_time"]) + 900_000          # sinyal mumunun kapanışı
            m = cd.t >= start
            t, h, lo, c = cd.t[m], cd.h[m], cd.l[m], cd.c[m]
            entry, stop, d = float(r["entry"]), float(r["stop"]), int(r["direction"])
            fill_mask = (lo <= entry) & (h >= entry)
            fill_idx = np.where(fill_mask & (t < start + FILL_WINDOW_MS))[0]
            if not len(fill_idx):
                if now - start > FILL_WINDOW_MS:
                    store.exec("UPDATE setups SET status = 'IPTAL', closed = ? WHERE id = ?", (time.time(), r["id"]))
                continue
            i0 = int(fill_idx[0])
            end = start + HORIZON_MS
            seg = slice(i0, None)
            unit = abs(entry - stop)
            r_lv = (abs(r["tp1"] - entry) / unit, abs(r["tp2"] - entry) / unit, abs(r["tp3"] - entry) / unit)
            # giriş mumu içinde stop riskini temkinli say: giriş mumundan itibaren simüle et
            res, _, _, done = simulate_trade(h[seg], lo[seg], c[seg], entry, unit, d, r_lv)
            if done or now >= end:
                status = "KAPANDI"
                store.exec("UPDATE setups SET status = ?, outcome_r = ?, closed = ? WHERE id = ?",
                           (status, float(res), time.time(), r["id"]))
                r = dict(r, outcome_r=float(res), status=status)
                closed.append(r)
            elif r["status"] == "BEKLIYOR":
                store.exec("UPDATE setups SET status = 'ACIK' WHERE id = ?", (r["id"],))
    return closed


def priors(store: Store) -> dict[str, dict[str, float]]:
    """Piyasa × model öncül çarpanı: ortalama R'ye göre, örneklem büyüdükçe güçlenen büzülme."""
    rows = store.query("SELECT market, state, outcome_r FROM setups WHERE status = 'KAPANDI'")
    agg: dict[tuple[str, str], list[float]] = {}
    for r in rows:
        agg.setdefault((r["market"], r["state"]), []).append(float(r["outcome_r"]))
    out: dict[str, dict[str, float]] = {}
    for (mk, st), vals in agg.items():
        n = len(vals)
        mean = max(-1.0, min(1.0, sum(vals) / n))
        shrink = n / (n + 10)
        out.setdefault(mk, {})[st] = round(max(0.4, min(1.6, 1 + 0.6 * shrink * mean)), 3)
    return out


def stats(store: Store, days: int | None = None) -> dict:
    sql = "SELECT market, state, grade, alerted, outcome_r FROM setups WHERE status = 'KAPANDI'"
    params: tuple = ()
    if days:
        sql += " AND created >= ?"
        params = (time.time() - days * 86400,)
    rows = store.query(sql, params)

    def summary(vals: list[float]) -> dict:
        if not vals:
            return {"n": 0}
        wins = sum(1 for v in vals if v > 0)
        gp = sum(v for v in vals if v > 0)
        gl = -sum(v for v in vals if v < 0)
        return {"n": len(vals), "win": wins / len(vals), "avg_r": sum(vals) / len(vals), "sum_r": sum(vals),
                "pf": (gp / gl) if gl > 0 else math.inf}

    by_state = {s: summary([float(r["outcome_r"]) for r in rows if r["state"] == s]) for s in STATES}
    by_grade = {g: summary([float(r["outcome_r"]) for r in rows if r["grade"] == g]) for g in ("A+", "A", "B")}
    by_market = {m: summary([float(r["outcome_r"]) for r in rows if r["market"] == m]) for m in MARKETS}
    alerted = summary([float(r["outcome_r"]) for r in rows if r["alerted"]])
    return {"all": summary([float(r["outcome_r"]) for r in rows]), "alerted": alerted,
            "by_state": by_state, "by_grade": by_grade, "by_market": by_market}
