"""Orkestrasyon: sürekli tarama, kurulum bildirimi, sonuç takibi, planlı raporlar, Telegram komutları."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone

from . import learning, noise, report, trend
from .config import ALIASES, MARKETS, settings
from .data import MarketData, NewsCalendar
from .paper import PaperBook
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
        self.last_scan = 0.0
        self.scan_errors = 0
        self.started = time.time()
        self.alerts_on = self.store.get("alerts_on", settings.alerts_enabled)
        self.paper = PaperBook(self.store)
        self.noise: dict[str, noise.NoiseDay] = {}
        self.trend: dict[str, trend.TrendState | None] = {}
        self.trend_at = 0.0

    def priors(self) -> dict[str, dict[str, float]]:
        return learning.priors(self.store)

    # ------------------------------------------------------------------ tarama
    async def scan(self) -> None:
        if settings.news_filter:
            await self.news.refresh(self.data.http)
        self.latest = await analyse_all(self.data, self.priors(), self.news)
        self.last_scan = time.time()
        min_rank = GRADE_RANK.get(settings.min_alert_grade, 1)
        for key, a in self.latest.items():
            if isinstance(a, Exception):
                log.warning("%s analiz hatası: %r", key, a)
                continue
            for s in a.setups:
                send = (self.alerts_on and GRADE_RANK[s.grade] <= min_rank
                        and not learning.recently_alerted(self.store, s.market, s.direction))
                if learning.record(self.store, s, alerted=send) and send:
                    await self.tg.send(report.setup_msg(s))
        await self._noise_step()
        closed = await learning.resolve_open(self.store, self.data)
        for r in closed:
            if r.get("alerted"):
                icon = "✅" if r["outcome_r"] > 0 else "❌" if r["outcome_r"] < 0 else "➖"
                await self.tg.send(f"{icon} <b>Kurulum sonucu</b> · {r['market']} {r['state']} {r['grade']}: "
                                   f"<b>{r['outcome_r']:+.2f}R</b>\n<i>Plan simülasyonu (TP1 %50 · TP2 %40 · "
                                   f"TP3 %10, stop taşıma ile).</i>")

    async def _noise_step(self) -> None:
        now_ms = int(time.time() * 1000)
        for mk in noise.NOISE_MARKETS:
            try:
                cd = await self.data.candles(mk, "15m", 3000)
                day = noise.evaluate(mk, cd, now_ms)
            except Exception:  # noqa: BLE001
                log.exception("gürültü alanı %s", mk)
                continue
            self.noise[mk] = day
            for msg in self.paper.update(day):
                if settings.noise_alerts:
                    await self.tg.send(msg)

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
    def _due(self, now: datetime) -> list[str]:
        out = []
        for i, hm in enumerate(t.strip() for t in settings.report_times_utc.split(",") if t.strip()):
            h, m = (int(x) for x in hm.split(":"))
            if (now.hour, now.minute) >= (h, m):
                key = f"rep:{now:%Y-%m-%d}:{hm}"
                if not self.store.get(key):
                    self.store.set(key, 1)
                    out.append("plan" if i == 0 else "kapanis" if i == 2 else "durum")
        if now.weekday() == 6 and now.hour >= 18:
            key = f"lab:{now:%G-W%V}"
            if not self.store.get(key):
                self.store.set(key, 1)
                out.append("lab")
        return out

    async def schedule_loop(self) -> None:
        await asyncio.sleep(30)
        now = datetime.now(timezone.utc)
        if not self.store.get(f"boot:{now:%Y-%m-%d}"):
            self.store.set(f"boot:{now:%Y-%m-%d}", 1)
            self._due(now)  # açılışta geçmiş saatleri gönderilmiş say
            await self.tg.send("⚛️ <b>IMPERION QUANTUM çevrimiçi</b>\nBTC · ETH · NASDAQ · GOLD izleniyor.\n/yardim")
        while True:
            try:
                for kind in self._due(datetime.now(timezone.utc)):
                    await self.tg.send(await self.build_report(kind))
            except Exception:  # noqa: BLE001
                log.exception("rapor hatası")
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
            await self.refresh_trend()
            if self.trend:
                parts += ["", "📈 <b>Uzun vadeli trend</b>"] + [f"{mk}: {report.trend_line(st)}"
                                                              for mk, st in self.trend.items()]
        if self.noise:
            parts += ["", "⚡ <b>Gün içi momentum</b> (kâğıt test, NY seansı)"] + \
                     [f"{mk}: {report.noise_line(d)}" for mk, d in self.noise.items()]
        for a in self.latest.values():
            if isinstance(a, Analysis):
                parts += ["", report.analysis_msg(a, compact=True)]
        if kind == "kapanis":
            ps = self.paper.stats(1)
            parts += ["", "📒 Bugünkü kâğıt momentum: " + " · ".join(
                f"{mk} {v['n']} işlem brüt {v['gross'] * 100:+.2f}%" for mk, v in ps.items())]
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
            return report.noise_msg(self.noise, self.paper.stats(30), self.paper.stats())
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
        await asyncio.gather(self.scan_loop(), self.schedule_loop(), self.tg.poll(self.handle))

    def health(self) -> dict:
        return {
            "ok": self.scan_errors < 3 and (time.time() - self.last_scan < 1200 or time.time() - self.started < 600),
            "last_scan_age_s": round(time.time() - self.last_scan) if self.last_scan else None,
            "scan_errors": self.scan_errors, "telegram": self.tg.enabled, "dry_run": self.tg.dry_run,
            "alerts_on": self.alerts_on, "db": "postgres" if self.store.pg else "sqlite",
            "news_feed": self.news.ok,
            "trend": {mk: (round(st.signal, 2), round(st.exposure, 2)) if st else None for mk, st in self.trend.items()},
            "noise": {mk: {"ready": d.ready, "position": d.position} for mk, d in self.noise.items()},
            "sources": {k: {"in_last_bar": [s.name for s in sts if s.in_last_bar],
                            "unreachable": {s.name: s.error for s in sts if s.error}}
                        for k, sts in self.data.status.items()},
        }
