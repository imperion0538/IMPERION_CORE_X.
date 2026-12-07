"""Orkestrasyon: sürekli tarama, kurulum bildirimi, sonuç takibi, planlı raporlar, Telegram komutları."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone

from . import daytrade, learning, noise, report, trend
from .config import ALIASES, MARKETS, settings
from .data import MarketData, NewsCalendar
from .paper import PaperBook, SignalLedger
from .storage import Store
from .strategy import Analysis, analyse, analyse_all
from .telegram import Telegram

log = logging.getLogger("quantum.engine")
GRADE_RANK = {"A+": 0, "A": 1, "B": 2}


class Engine:
    def __init__(self):
        self.data = MarketData()
        self.store = Store(settings.database_url)
        self.tg = Telegram(settings.telegram_token, settings.telegram_chat_id, settings.dry_run)
        self.news = NewsCalendar()
        self.latest: dict[str, Analysis | Exception] = {}
        self._scan_lock = asyncio.Lock()
        self.last_scan = 0.0
        self.scan_errors = 0
        self.started = time.time()
        self.alerts_on = self.store.get("alerts_on", settings.alerts_enabled)
        self.paper = PaperBook(self.store)
        self.ledger = SignalLedger(self.store)
        self.orb: dict[str, daytrade.OrbDay] = {}
        self.funding: dict[str, dict] = {}       # son fonlama sırası / sinyali (gösterim için)
        self.funding_at: dict[str, float] = {}
        self.noise: dict[str, noise.NoiseDay] = {}
        self.trend: dict[str, trend.TrendState | None] = {}
        self.trend_at = 0.0

    def priors(self) -> dict[str, dict[str, float]]:
        return learning.priors(self.store)

    # ------------------------------------------------------------------ tarama
    async def scan(self) -> None:
        async with self._scan_lock:
            await self._scan()

    async def _scan(self) -> None:
        if settings.news_filter:
            await self.news.refresh(self.data.http)
        self.latest = await analyse_all(self.data, self.priors(), self.news)
        min_rank = GRADE_RANK.get(settings.min_alert_grade, 1)
        for key, a in self.latest.items():
            if isinstance(a, Exception):
                log.warning("%s analiz hatası: %r", key, a)
                continue
            for s in a.setups:
                send = (self.alerts_on and GRADE_RANK[s.grade] <= min_rank
                        and not learning.recently_alerted(self.store, s.market, s.direction))
                if learning.record(self.store, s, alerted=False) and send:
                    if await self.tg.send(report.setup_msg(s)):
                        self.store.exec("UPDATE setups SET alerted = 1 WHERE id = ?",
                                        (learning.setup_id(s),))
        await self._noise_step()
        closed = await learning.resolve_open(self.store, self.data)
        for r in closed:
            if r.get("alerted"):
                icon = "✅" if r["outcome_r"] > 0 else "❌" if r["outcome_r"] < 0 else "➖"
                await self.tg.send(f"{icon} <b>Kurulum sonucu</b> · {r['market']} {r['state']} {r['grade']}: "
                                   f"<b>{r['outcome_r']:+.2f}R</b>\n<i>Plan simülasyonu (TP1 %50 · TP2 %40 · "
                                   f"TP3 %10, stop taşıma ile).</i>")

        if not any(isinstance(a, Analysis) for a in self.latest.values()):
            raise RuntimeError("Hiçbir piyasa analiz edilemedi")
        self.last_scan = time.time()

    async def _noise_step(self) -> None:
        """Gün içi sinyaller: gürültü alanı (BTC/ETH), Londra kırılımı (BTC), fonlama aşırılığı (BTC/ETH)."""
        now_ms = int(time.time() * 1000)
        for mk in sorted(set(noise.NOISE_MARKETS) | set(daytrade.ORB_MARKETS) | set(daytrade.FUND_MARKETS)):
            try:
                cd = await self.data.candles(mk, "15m", 3000)
            except Exception:  # noqa: BLE001
                log.exception("15m mumlar %s", mk)
                continue
            steps = []
            if mk in noise.NOISE_MARKETS:
                steps.append(self._noise_market(mk, cd, now_ms))
            if mk in daytrade.ORB_MARKETS:
                steps.append(self._orb_market(mk, cd, now_ms))
            if mk in daytrade.FUND_MARKETS and settings.funding_signals:
                steps.append(self._funding_market(mk, cd, now_ms))
            for step in steps:
                try:
                    await step
                except Exception:  # noqa: BLE001
                    log.exception("gün içi sinyal %s", mk)

    async def _noise_market(self, mk: str, cd, now_ms: int) -> None:
        day = noise.evaluate(mk, cd, now_ms)
        self.noise[mk] = day
        for msg in self.paper.update(day):
            if settings.noise_alerts:
                await self.tg.send(msg)

    async def _orb_market(self, mk: str, cd, now_ms: int) -> None:
        o = daytrade.orb_evaluate(mk, cd, now_ms)
        self.orb[mk] = o
        key = f"orb:{mk}:{o.date}"
        previous = set(self.store.get(key, []))
        done = previous.copy()
        msgs = []
        if o.hi is not None and "plan" not in done and o.status in ("emir", "aktif"):
            done.add("plan")
            msgs.append(report.orb_plan_msg(o))
        if o.direction and "entry" not in done:
            done.add("entry")
            if now_ms - o.entry_ms <= 35 * 60_000:  # yeniden başlatmada eski girişi bildirme
                msgs.append(report.orb_entry_msg(o))
        if o.status in ("stop", "kapandi") and "end" not in done:
            done.add("end")
            net = self.ledger.record(f"orb:{mk}:{o.date}", "Londra kırılımı", mk, o.direction,
                                     o.entry_ms / 1000, o.entry, o.stop, o.exit, o.r)
            msgs.append(report.orb_end_msg(o, net))
        if o.status in ("iptal", "pencere") and "plan" in done and "end" not in done:
            done.add("end")
            msgs.append(report.orb_cancel_msg(o))
        if done != previous:
            self.store.set(key, sorted(done))
        if settings.trial_alerts:
            for m in msgs:
                await self.tg.send(m)

    async def _funding_series(self, mk: str, max_age: float = 3600):
        hit = self.funding.get(mk)
        if hit and "series" in hit and time.time() - self.funding_at.get(mk, 0) < max_age:
            return hit["series"]
        series = await daytrade.fetch_funding(self.data, mk)
        self.funding_at[mk] = time.time()
        self.funding.setdefault(mk, {})["series"] = series
        return series

    async def _funding_market(self, mk: str, cd, now_ms: int) -> None:
        open_key = f"fund:open:{mk}"
        tr = self.store.get(open_key)
        if tr:
            res = daytrade.funding_progress(tr, cd, now_ms)
            if res:
                net = self.ledger.record(f"fund:{mk}:{tr['bar_ms']}", "Fonlama", mk, tr["direction"],
                                         tr["bar_ms"] / 1000, tr["entry"], tr["stop"], res["exit"], res["r"])
                self.store.set(open_key, None)
                if settings.trial_alerts:
                    await self.tg.send(report.funding_end_msg(mk, tr, res, net))
        i = daytrade.funding_decision_bar(cd, now_ms)
        if i is None:
            return
        day_key = f"fund:day:{mk}:{int(cd.t[i])}"
        if self.store.get(day_key):
            return
        hours, rates = await self._funding_series(mk, max_age=600)
        sig = daytrade.funding_signal(cd, i, hours, rates)
        if sig is None:
            return
        self.store.set(day_key, 1)
        self.funding[mk].update(last=sig)
        if sig["direction"] and not self.store.get(open_key):
            self.store.set(open_key, {k: sig[k] for k in ("direction", "entry", "stop", "target", "end_ms",
                                                          "bar_ms", "rank")})
            if settings.trial_alerts:
                await self.tg.send(report.funding_entry_msg(mk, sig))

    async def funding_now(self) -> dict:
        """Gösterim için güncel fonlama sırası (şimdiki an)."""
        out = {}
        if not settings.funding_signals:
            return out
        for mk in daytrade.FUND_MARKETS:
            try:
                hours, rates = await self._funding_series(mk)
                out[mk] = {"rank": daytrade.funding_rank(hours, rates, int(time.time() * 1000)),
                           "open": self.store.get(f"fund:open:{mk}")}
            except Exception:  # noqa: BLE001
                log.exception("fonlama %s", mk)
                out[mk] = {"rank": None, "open": self.store.get(f"fund:open:{mk}")}
        return out

    async def refresh_trend(self, force: bool = False) -> None:
        if not force and time.time() - self.trend_at < 3600:
            return
        self.trend_at = time.time()
        for mk in MARKETS:
            try:
                dates, closes = await trend.fetch_daily(self.data, mk)
                st = trend.compute(mk, dates, closes)
            except Exception:  # noqa: BLE001
                log.exception("trend %s", mk)
                continue
            self.trend[mk] = st
            if st is None:
                continue
            prev = self.store.get(f"trend:sig:{mk}")
            self.store.set(f"trend:sig:{mk}", st.signal)
            if prev is not None and prev != st.signal and settings.trend_alerts:
                arrow = "⬆️" if st.signal > prev else "⬇️"
                await self.tg.send(f"{arrow} <b>Trend sinyali değişti · {mk}</b> ({st.date} kapanışı)\n"
                                   f"{prev:+.2f} → {st.signal:+.2f} · {report.trend_line(st)}\n/trend")

    async def scan_loop(self) -> None:
        while True:
            try:
                await self.scan()
                self.scan_errors = 0
                await self.refresh_trend()
            except Exception:  # noqa: BLE001
                self.scan_errors += 1
                log.exception("tarama hatası")
            period = max(60, settings.scan_seconds)
            await asyncio.sleep(period - (time.time() % period) + 20)

    # ------------------------------------------------------------------ raporlar
    def _due(self, now: datetime) -> list[tuple[str, str]]:
        out = []
        for i, hm in enumerate(t.strip() for t in settings.report_times_utc.split(",") if t.strip()):
            try:
                report_time = datetime.strptime(hm, "%H:%M").time()
            except ValueError:
                log.warning("Geçersiz rapor saati: %r", hm)
                continue
            if now.time() >= report_time:
                key = f"rep:{now:%Y-%m-%d}:{hm}"
                if not self.store.get(key):
                    out.append((key, "plan" if i == 0 else "kapanis" if i == 2 else "durum"))
        if now.weekday() == 6 and now.hour >= 18:
            key = f"lab:{now:%G-W%V}"
            if not self.store.get(key):
                out.append((key, "lab"))
        return out

    async def schedule_loop(self) -> None:
        if not self.tg.enabled and not self.tg.dry_run:
            return
        await asyncio.sleep(30)
        startup = True
        while True:
            now = datetime.now(timezone.utc)
            try:
                boot_key = f"boot:{now:%Y-%m-%d}"
                if startup and not self.store.get(boot_key):
                    for key, _ in self._due(now):
                        self.store.set(key, 1)
                    self.store.set(boot_key, 1)
                    await self.tg.send("⚛️ <b>IMPERION QUANTUM çevrimiçi</b>\n"
                                       "BTC · ETH · NASDAQ · GOLD izleniyor.\n/yardim")
                startup = False
                for key, kind in self._due(now):
                    try:
                        sent = await self.tg.send(await self.build_report(kind))
                        if sent or self.tg.dry_run:
                            self.store.set(key, 1)
                    except Exception:  # noqa: BLE001
                        log.exception("rapor hatası: %s", kind)
            except Exception:  # noqa: BLE001
                log.exception("rapor zamanlayıcı hatası")
            await asyncio.sleep(30)

    async def build_report(self, kind: str) -> str:
        if kind == "lab":
            return report.stats_msg(learning.stats(self.store, 7), "Haftalık strateji laboratuvarı") + \
                "\n\n" + report.priors_msg(self.priors())
        if not self.latest or time.time() - self.last_scan > 900:
            await self.scan()
        title = {"plan": "☀️ <b>Günün planı</b> (Londra öncesi)", "durum": "🗽 <b>New York öncesi durum</b>",
                 "kapanis": "🌙 <b>Gün sonu</b>"}[kind]
        parts = [title, f"<i>{report.tr_time()} TR</i>"]
        up = self.news.upcoming(24)
        if up:
            parts += ["", "📰 <b>Yüksek etkili ABD haberleri (24s)</b>"] + \
                     [f"• {report.tr_time(ts)} TR — {t}" for ts, t in up[:6]]
        if kind == "plan":
            parts += ["", report.day_schedule_msg(await self.funding_now())]
        if self.noise:
            parts += ["", "⚡ <b>Gün içi momentum</b> (NY seansı)"] + \
                     [f"{mk}: {report.noise_line(d)}" for mk, d in self.noise.items()]
        for a in self.latest.values():
            if isinstance(a, Analysis):
                parts += ["", report.analysis_msg(a, compact=True)]
        if kind == "kapanis":
            ps = self.paper.stats(1)
            parts += ["", "📒 Bugünkü momentum sinyalleri: " + " · ".join(
                f"{mk} {v['n']} işlem net {v['net'] * 100:+.2f}%" for mk, v in ps.items())]
            ls = self.ledger.stats(1)
            if ls:
                parts.append("🧪 Bugünkü deneme sinyalleri: " + " · ".join(
                    f"{k} {v['n']} işlem net {v['net_r']:+.2f}R" for k, v in ls.items()))
            st = learning.stats(self.store, 1)
            parts += ["", f"🧪 Bugün sonuçlanan kurulum: {st['all'].get('n', 0)}"
                      + (f" · ort {st['all']['avg_r']:+.2f}R" if st['all'].get('n') else "")]
        return "\n".join(parts)

    # ------------------------------------------------------------------ komutlar
    async def handle(self, cmd: str, args: list[str]) -> str | None:
        if cmd in ("start", "yardim", "help"):
            return report.HELP_MSG
        if cmd == "sessiz":
            self.alerts_on = False
            self.store.set("alerts_on", False)
            return "🔕 Anlık kurulum bildirimleri kapalı. Planlı raporlar sürüyor. /aktif ile aç."
        if cmd == "aktif":
            self.alerts_on = True
            self.store.set("alerts_on", True)
            return "🔔 Anlık kurulum bildirimleri açık."
        if cmd == "istatistik":
            return report.stats_msg(learning.stats(self.store))
        if cmd == "agirlik":
            return report.priors_msg(self.priors())
        if cmd == "kaynak":
            if not self.data.status or time.time() - self.last_scan > 600:
                await self.scan()
            return report.sources_msg(self.data.status)
        if cmd == "trend":
            await self.refresh_trend(force=not self.trend)
            return report.trend_msg(self.trend)
        if cmd == "gun":
            if not self.noise or time.time() - self.last_scan > 600:
                await self.scan()
            return report.daytrade_msg(self.noise, self.orb, await self.funding_now(),
                                       self.paper.stats(30), self.paper.stats(),
                                       self.ledger.stats(30), self.ledger.stats())
        if cmd == "plan":
            return await self.build_report("plan")
        if cmd == "kurulum":
            if not self.latest or time.time() - self.last_scan > 600:
                await self.scan()
            good = [s for an in self.latest.values() if isinstance(an, Analysis) for s in an.setups
                    if s.grade in ("A+", "A")]
            if not good:
                return "🎯 Şu an aktif A+/A kurulum yok. Tetik seviyeleri için /analiz."
            return "\n\n".join(report.setup_msg(s) for s in good[:3])
        if cmd == "analiz":
            if args:
                key = ALIASES.get(args[0].upper())
                if not key:
                    return "Piyasa: btc · eth · nasdaq · gold"
                an = await analyse(self.data, MARKETS[key], self.priors().get(key), self.news)
                self.latest[key] = an
                return report.analysis_msg(an)
            await self.scan()
            return "\n\n".join(report.analysis_msg(x, compact=True) for x in self.latest.values()
                               if isinstance(x, Analysis))
        return "Bilinmeyen komut. /yardim"

    # ------------------------------------------------------------------ yaşam döngüsü
    async def run(self) -> None:
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.scan_loop())
            tasks.create_task(self.schedule_loop())
            tasks.create_task(self.tg.poll(self.handle))

    def health(self) -> dict:
        return {
            "ok": self.scan_errors < 3 and (time.time() - self.last_scan < 1200 or time.time() - self.started < 600),
            "last_scan_age_s": round(time.time() - self.last_scan) if self.last_scan else None,
            "scan_errors": self.scan_errors, "telegram": self.tg.enabled, "dry_run": self.tg.dry_run,
            "alerts_on": self.alerts_on, "db": "postgres" if self.store.pg else "sqlite",
            "news_feed": self.news.ok,
            "trend": {mk: (round(st.signal, 2), round(st.exposure, 2)) if st else None for mk, st in self.trend.items()},
            "noise": {mk: {"ready": d.ready, "position": d.position} for mk, d in self.noise.items()},
            "orb": {mk: o.status for mk, o in self.orb.items()},
            "funding_open": {mk: bool(self.store.get(f"fund:open:{mk}")) for mk in daytrade.FUND_MARKETS},
            "sources": {k: {"in_last_bar": [s.name for s in sts if s.in_last_bar],
                            "unreachable": {s.name: s.error for s in sts if s.error}}
                        for k, sts in self.data.status.items()},
        }
