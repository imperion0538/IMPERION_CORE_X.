"""Orkestrasyon: sürekli tarama, kurulum bildirimi, sonuç takibi, planlı raporlar, Telegram komutları."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import asdict
from datetime import datetime, timezone

from . import learning, report, risk
from .config import ALIASES, MARKETS, settings
from .data import HyperliquidClient, NewsCalendar
from .storage import Store
from .strategy import Analysis, analyse, analyse_all
from .telegram import Telegram

log = logging.getLogger("quantum.engine")
GRADE_RANK = {"A+": 0, "A": 1, "B": 2}


def _num(s: str) -> float:
    """'196262', '-1200', '+850', '196.262', '196.262,50', '$1,5' → float (TR biçimi desteklenir)."""
    s = s.strip().replace("$", "").replace(" ", "")
    if "," in s:
        return float(s.replace(".", "").replace(",", "."))
    if re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+", s):
        return float(s.replace(".", ""))
    return float(s)


class Engine:
    def __init__(self):
        self.client = HyperliquidClient()
        self.store = Store(settings.database_url)
        self.tg = Telegram(settings.telegram_token, settings.telegram_chat_id, settings.dry_run)
        self.news = NewsCalendar()
        self.latest: dict[str, Analysis | Exception] = {}
        self.last_scan = 0.0
        self.scan_errors = 0
        self.started = time.time()
        acc = self.store.get("account")
        if acc:
            self.acc = risk.AccountState(**acc)
        else:
            self.acc = risk.AccountState(equity=settings.start_equity, day_start_balance=settings.start_equity)
        self.alerts_on = self.store.get("alerts_on", settings.alerts_enabled)

    # ------------------------------------------------------------------ durum
    def save_account(self) -> None:
        self.acc.updated = report.tr_time() + " TR"
        self.store.set("account", asdict(self.acc))

    def priors(self) -> dict[str, dict[str, float]]:
        return learning.priors(self.store)

    # ------------------------------------------------------------------ tarama
    async def scan(self) -> None:
        if self.acc.roll():
            self.save_account()
        if settings.news_filter:
            await self.news.refresh(self.client._client)
        self.latest = await analyse_all(self.client, self.acc, self.priors(), self.news)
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
        closed = await learning.resolve_open(self.store, self.client)
        for r in closed:
            if r.get("alerted"):
                icon = "✅" if r["outcome_r"] > 0 else "❌" if r["outcome_r"] < 0 else "➖"
                await self.tg.send(f"{icon} <b>Kurulum sonucu</b> · {r['market']} {r['state']} {r['grade']}: "
                                   f"<b>{r['outcome_r']:+.2f}R</b>\n<i>Sistem simülasyonu — gerçek işlem sonucunu "
                                   f"/islem ile gir.</i>")

    async def scan_loop(self) -> None:
        while True:
            try:
                await self.scan()
                self.scan_errors = 0
            except Exception:  # noqa: BLE001
                self.scan_errors += 1
                log.exception("tarama hatası")
            # bir sonraki 5 dakikalık mum kapanışından 20 sn sonra
            period = max(60, settings.scan_seconds)
            now = time.time()
            await asyncio.sleep(period - (now % period) + 20)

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
        # açılışta geçmiş saatleri "gönderildi" say (yeniden başlatmada yağmur olmasın)
        now = datetime.now(timezone.utc)
        if not self.store.get(f"boot:{now:%Y-%m-%d}"):
            self.store.set(f"boot:{now:%Y-%m-%d}", 1)
            self._due(now)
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
        title = {"plan": "☀️ <b>Günlük plan</b> (Londra öncesi)", "durum": "🗽 <b>NY öncesi durum</b>",
                 "kapanis": "🌙 <b>Gün sonu</b>"}[kind]
        parts = [title, "", report.account_msg(self.acc)]
        up = self.news.upcoming(24)
        if up:
            parts += ["", "📰 <b>Yüksek etkili ABD haberleri (24s)</b>"] + \
                     [f"• {report.tr_time(ts)} TR — {t}" for ts, t in up[:6]]
        for a in self.latest.values():
            if isinstance(a, Analysis):
                parts += ["", report.analysis_msg(a, compact=True)]
        if kind == "kapanis":
            st = learning.stats(self.store, 1)
            parts += ["", f"🧪 Bugün çözülen kurulum: {st['all'].get('n', 0)}"
                      + (f" · ort {st['all']['avg_r']:+.2f}R" if st['all'].get('n') else ""),
                      "", "📝 Günlüğü kapat: <code>/pnl &lt;bugünkü K/Z&gt;</code> ve <code>/equity &lt;öz sermaye&gt;</code>"]
        return "\n".join(parts)

    # ------------------------------------------------------------------ komutlar
    async def handle(self, cmd: str, args: list[str]) -> str | None:
        a = self.acc
        if cmd in ("start", "yardim", "help"):
            return report.HELP_MSG
        if cmd == "kurallar":
            return report.RULES_MSG
        if cmd in ("hesap", "risk"):
            return report.account_msg(a)
        if cmd == "equity" and args:
            a.roll()
            old = a.equity
            a.equity = _num(args[0])
            if a.day_pnl == 0 and a.trades_today == 0 and abs(a.day_start_balance - old) < 1e-6:
                a.day_start_balance = a.equity      # gün içinde ilk giriş: gün başı = öz sermaye
            else:
                a.week_pnl += (a.equity - a.day_start_balance) - a.day_pnl
                a.day_pnl = a.equity - a.day_start_balance
            self.save_account()
            return report.account_msg(a)
        if cmd == "pnl" and args:
            a.roll()
            v = _num(args[0])
            a.week_pnl += v - a.day_pnl
            a.day_pnl = v
            a.day_start_balance = a.equity - v      # öz sermaye sabit, gün başı geri hesaplanır
            self.save_account()
            return report.account_msg(a)
        if cmd == "islem" and args:
            a.roll()
            v = _num(args[0])
            a.day_pnl += v
            a.week_pnl += v
            a.equity += v
            a.trades_today += 1
            a.losses_in_row = a.losses_in_row + 1 if v < 0 else 0
            self.save_account()
            self.store.note("islem", f"{v:+.2f}")
            return report.account_msg(a)
        if cmd == "acik" and len(args) >= 2:
            a.open_positions = int(args[0])
            a.open_risk = _num(args[1])
            self.save_account()
            return report.account_msg(a)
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
                an = await analyse(self.client, MARKETS[key], self.acc, self.priors().get(key), self.news)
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
            "scan_errors": self.scan_errors, "telegram": self.tg.enabled, "dry_run": self.tg.dry_run, "alerts_on": self.alerts_on,
            "db": "postgres" if self.store.pg else "sqlite", "news_feed": self.news.ok,
            "markets": list(MARKETS),
        }
