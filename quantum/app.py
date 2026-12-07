"""Web katmanı: sağlık kontrolü, JSON API ve hafif panel."""
from __future__ import annotations

import asyncio
import html
import logging
import time
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse

from . import learning, report
from .config import ALIASES
from .engine import Engine
from .qengine import STATE_NAME_TR
from .strategy import Analysis

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
engine: Engine | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global engine
    running = engine = Engine()
    task = asyncio.create_task(running.run())
    try:
        yield
    finally:
        engine = None
        task.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await task
        finally:
            try:
                await asyncio.gather(running.data.close(), running.tg.close())
            finally:
                running.store.close()


app = FastAPI(title="IMPERION QUANTUM", lifespan=lifespan)


def _eng() -> Engine:
    if engine is None:
        raise HTTPException(503, "başlatılıyor")
    return engine


def _an_dict(a: Analysis) -> dict:
    return {
        "market": a.market.key, "price": a.price, "change_24h": a.change_24h, "dirs": a.dirs,
        "f15": a.f15, "f1h": a.f1h, "f4h": a.f4h,
        "superposition": {s: round(p, 4) for s, p in a.qstate.ranked()}, "uncertainty": a.qstate.vacuum,
        "entropy": a.qstate.entropy,
        "levels_above": [(lv.price, lv.kind) for lv in a.levels_above],
        "levels_below": [(lv.price, lv.kind) for lv in a.levels_below],
        "break_up": a.break_up, "break_down": a.break_down,
        "setups": [s.to_dict() for s in a.setups], "bar_time": a.bar_time,
    }


@app.get("/health")
def health():
    e = _eng()
    h = e.health()
    return JSONResponse(h, status_code=200 if h["ok"] else 503)


@app.get("/")
def root():
    return {"name": "IMPERION QUANTUM", "panel": "/panel", "health": "/health",
            "api": ["/api/analysis", "/api/analysis/{btc|eth|nasdaq|gold}", "/api/setups", "/api/stats",
                    "/api/trend", "/api/momentum"]}


@app.get("/api/trend")
def trend_api():
    e = _eng()
    return {mk: (st.__dict__ if st else None) for mk, st in e.trend.items()}


@app.get("/api/momentum")
def momentum_api():
    e = _eng()
    return {"today": {mk: {k: v for k, v in d.__dict__.items()} for mk, d in e.noise.items()},
            "orb": {mk: o.__dict__ for mk, o in e.orb.items()},
            "signals_30d": e.paper.stats(30), "signals_all": e.paper.stats(),
            "trial_30d": e.ledger.stats(30), "trial_all": e.ledger.stats()}


@app.get("/api/analysis")
def all_analysis():
    e = _eng()
    return {k: (_an_dict(a) if isinstance(a, Analysis) else {"error": repr(a)}) for k, a in e.latest.items()}


@app.get("/api/analysis/{market}")
def one_analysis(market: str):
    e = _eng()
    key = ALIASES.get(market.upper())
    a = e.latest.get(key) if key else None
    if not isinstance(a, Analysis):
        raise HTTPException(404, "analiz yok")
    return _an_dict(a)


@app.get("/api/setups")
def setups(limit: int = Query(50, ge=0)):
    e = _eng()
    rows = e.store.query("SELECT id, created, market, state, direction, grade, entry, stop, tp1, tp2, tp3, prob, "
                         "ev_r, p_tp1, alerted, status, outcome_r FROM setups ORDER BY created DESC LIMIT ?",
                         (min(limit, 500),))
    return rows


@app.get("/api/stats")
def stats():
    e = _eng()
    return {"stats": learning.stats(e.store), "priors": learning.priors(e.store)}


@app.get("/panel", response_class=HTMLResponse)
def panel():
    e = _eng()
    cards = []
    for k, a in e.latest.items():
        if not isinstance(a, Analysis):
            cards.append(f"<div class='card'><h2>{k}</h2><p class='bad'>veri hatası</p></div>")
            continue
        sup = "".join(
            f"<div class='row'><span>{STATE_NAME_TR[s]}</span><div class='bar'><i style='width:{p * 100:.0f}%'></i>"
            f"</div><b>{p * 100:.0f}%</b></div>" for s, p in a.qstate.ranked()[:4] if p >= 0.02)
        sup += (f"<div class='row muted'><span>Belirsizlik</span><div class='bar'><i style='width:"
                f"{a.qstate.vacuum * 100:.0f}%'></i></div><b>{a.qstate.vacuum * 100:.0f}%</b></div>")
        st = "".join(
            f"<li class='{'long' if s.direction == 1 else 'short'}'>{s.grade} {s.side} "
            f"{STATE_NAME_TR[s.state].split()[0]} · giriş {report.px(k, s.entry)} · stop {report.px(k, s.stop)} · "
            f"TP1 {report.px(k, s.tps[0])}</li>" for s in a.setups if s.grade != "B")
        f = a.f15
        cards.append(f"""<div class='card'><h2>{html.escape(a.market.label)}</h2>
<div class='px'>{report.px(k, a.price)} <small>{report.pct(a.change_24h)}</small></div>
<p class='muted'>15m {report.arrow(a.dirs['15m'])} · 1S {report.arrow(a.dirs['1h'])} · 4S {report.arrow(a.dirs['4h'])}</p>
<p class='muted'>Isı {f['heat']:.0f} · Z {f['z']:+.2f} · ER {f['er']:.2f} · CTO {f['cto']:+.0f} · Hacim Z {f['vol_z']:+.1f}</p>
<p class='muted'>VWAP {report.px(k, f['vwap'])} · senaryo entropisi %{a.qstate.entropy * 100:.0f}</p>
{sup}<p class='muted'>Tetik ↑ {report.px(k, a.break_up)} · ↓ {report.px(k, a.break_down)}</p>
<ul>{st or "<li class='muted'>Aktif A+/A kurulum yok</li>"}</ul></div>""")
    news = "<br>".join(f"📰 {html.escape(report.tr_time(ts))} TR — {html.escape(t)}" for ts, t in e.news.upcoming(24)[:5])
    acc = news or "Önümüzdeki 24 saatte yüksek etkili ABD haberi yok."
    tr_rows = "".join(f"<div>{html.escape(mk)}: {html.escape(report.trend_line(st))}</div>" for mk, st in e.trend.items())
    nz_rows = "".join(f"<div>{html.escape(mk)}: {html.escape(report.noise_line(d))}</div>" for mk, d in e.noise.items())
    orb_rows = "".join(f"<div>{html.escape(mk)}: {html.escape(report.orb_line(o))}</div>" for mk, o in e.orb.items())
    acc += (f"<h3>⚡ Gün içi momentum (NY seansı)</h3>{nz_rows or '<div class=muted>hesaplanıyor</div>'}"
            f"<h3>⏱ Londra kırılımı (deneme)</h3>{orb_rows or '<div class=muted>hesaplanıyor</div>'}"
            f"<h3>📈 Uzun vadeli trend (bilgi)</h3>{tr_rows or '<div class=muted>hesaplanıyor</div>'}")
    age = int(time.time() - e.last_scan) if e.last_scan else -1
    return f"""<!doctype html><html lang='tr'><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width,initial-scale=1'><meta http-equiv='refresh' content='60'>
<title>IMPERION QUANTUM</title><style>
:root{{--bg:#0b0f17;--card:#131a26;--fg:#e6edf6;--mut:#8a97ab;--acc:#7aa2ff;--long:#2fbf71;--short:#e5484d}}
@media (prefers-color-scheme: light){{:root{{--bg:#f4f6fa;--card:#fff;--fg:#141a24;--mut:#5d6b80}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif;padding:16px}}
h1{{font-size:20px;margin:0 0 4px}}.grid{{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}}
.card{{background:var(--card);border-radius:12px;padding:14px}}h2{{margin:0;font-size:16px}}
.px{{font-size:26px;font-weight:700;margin:6px 0}}small{{font-size:13px;color:var(--mut)}}.muted{{color:var(--mut)}}
.row{{display:grid;grid-template-columns:110px 1fr 40px;gap:8px;align-items:center;font-size:13px;margin:3px 0}}
.bar{{background:#7aa2ff22;border-radius:4px;height:8px}}.bar i{{display:block;height:8px;background:var(--acc);border-radius:4px}}
ul{{padding-left:18px;margin:8px 0 0}}.long{{color:var(--long)}}.short{{color:var(--short)}}.bad{{color:var(--short)}}
.acc{{background:var(--card);border-radius:12px;padding:12px 14px;margin:12px 0}}h3{{font-size:14px;margin:10px 0 4px}}</style></head><body>
<h1>⚛️ IMPERION QUANTUM</h1><div class='muted'>Son tarama {age} sn önce · sayfa 60 sn'de yenilenir</div>
<div class='acc'>{acc}</div><div class='grid'>{''.join(cards)}</div>
<p class='muted'>Kaynak: çok borsalı uzlaşı — Coinbase, Binance, OKX, Bybit, Hyperliquid, Gemini (spot + vadeli); Nasdaq/Altın: OKX US100 / XAU, Coinbase altın vadeli (yedek: Yahoo). Karar destek bilgisidir, yatırım tavsiyesi değildir.</p></body></html>"""
