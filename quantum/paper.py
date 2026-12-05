"""Gün içi sinyal defteri — gürültü alanı momentumu. GERÇEK EMİR GÖNDERMEZ.

Her karar anında hedef pozisyon değişirse Telegram'a giriş / çıkış sinyali gider ve sanal sonuç
karar mumunun kapanış fiyatından kaydedilir. Net sonuç TRADE_COST (tek yön) maliyetiyle hesaplanır.
"""
from __future__ import annotations

import time

from .config import settings
from .noise import NoiseDay
from .storage import Store


def cost_label(c: float | None = None) -> str:
    c = settings.trade_cost if c is None else c
    return f"%{c * 100:.3f}".rstrip("0").rstrip(",.").replace(".", ",") + "/yön"


def _p(x: float) -> str:
    return f"{x:,.2f}"


class PaperBook:
    def __init__(self, store: Store, cost: float | None = None):
        self.store = store
        self.cost = settings.trade_cost if cost is None else cost

    def _key(self, mk: str) -> str:
        return f"paper:{mk}"

    def state(self, mk: str) -> dict:
        return self.store.get(self._key(mk), {"pos": 0, "entry": None, "opened": None, "date": None})

    def update(self, day: NoiseDay) -> list[str]:
        """Sinyal pozisyonunu gürültü alanı kararıyla eşitle; Telegram mesajlarını döndür."""
        mk = day.market
        st = self.state(mk)
        target = day.position if day.in_session else 0
        if target == st["pos"] or day.price is None:
            return []
        msgs = []
        px = day.price
        if st["pos"]:
            gross = st["pos"] * (px / st["entry"] - 1)
            net = gross - 2 * self.cost
            self.store.exec("INSERT INTO paper_trades (id, market, direction, opened, closed, entry, exit, gross)"
                            " VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (id) DO NOTHING",
                            (f"{mk}:{st['opened']}", mk, st["pos"], st["opened"], time.time(), st["entry"], px, gross))
            why = "seans sonu (16:00 NY)" if not day.in_session else (
                "ters banda geçti" if target else "çıkış seviyesinin ötesinde kapandı")
            icon = "✅" if net > 0 else "❌"
            msgs.append(f"🏁 <b>GÜN İÇİ · {mk} {'LONG' if st['pos'] == 1 else 'SHORT'} KAPAT</b> @ {_p(px)}\n"
                        f"Neden: {why}\n{icon} Giriş {_p(st['entry'])} → brüt {gross * 100:+.2f}% · "
                        f"net {net * 100:+.2f}% ({cost_label(self.cost)})")
            st = {"pos": 0, "entry": None, "opened": None, "date": day.date}
        if target:
            st = {"pos": target, "entry": px, "opened": time.time(), "date": day.date}
            band = day.upper if target == 1 else day.lower
            lvl = max(day.upper, day.vwap) if target == 1 else min(day.lower, day.vwap)
            msgs.append(
                f"⚡ <b>GÜN İÇİ SİNYAL · {mk} {'🟢 LONG' if target == 1 else '🔴 SHORT'}</b>\n"
                f"Giriş ≈ {_p(px)} (30 dk kapanışı)\n"
                f"Neden: fiyat gürültü alanının {'üstünde' if target == 1 else 'altında'} "
                f"(bant {_p(band)}, VWAP {_p(day.vwap)})\n"
                f"Çıkış: 30 dk kapanışı {_p(lvl)} {'altına' if target == 1 else 'üstüne'} geçerse "
                f"(seviye her yarım saatte güncellenir: /gun) · ters banda geçerse ters yöne dön · "
                f"en geç 16:00 NY kapat\n"
                f"<i>Gürültü alanı momentumu (Zarattini 2024). Bot emir vermez.</i>")
        self.store.set(self._key(mk), st)
        return msgs

    def stats(self, days: int | None = None) -> dict:
        sql, params = "SELECT market, gross FROM paper_trades", ()
        if days:
            sql += " WHERE closed >= ?"
            params = (time.time() - days * 86400,)
        rows = self.store.query(sql, params)
        out = {}
        for mk in sorted({r["market"] for r in rows} | {"BTC", "ETH"}):
            g = [float(r["gross"]) for r in rows if r["market"] == mk]
            out[mk] = {"n": len(g), "win": (sum(1 for x in g if x - 2 * self.cost > 0) / len(g)) if g else 0.0,
                       "gross": sum(g), "net": sum(x - 2 * self.cost for x in g)}
        return out


class SignalLedger:
    """Deneme sinyallerinin (Londra kırılımı, fonlama) sanal sonuçları, R cinsinden."""

    def __init__(self, store: Store, cost: float | None = None):
        self.store = store
        self.cost = settings.trade_cost if cost is None else cost

    def record(self, uid: str, strategy: str, market: str, d: int, opened: float, entry: float, stop: float,
               exit_: float, r: float) -> float:
        self.store.exec("INSERT INTO signal_trades (id, strategy, market, direction, opened, closed, entry, stop, "
                        "exit, r) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT (id) DO NOTHING",
                        (uid, strategy, market, d, opened, time.time(), entry, stop, exit_, r))
        return self.net_r(r, entry, stop)

    def net_r(self, r: float, entry: float, stop: float) -> float:
        return r - 2 * self.cost * entry / abs(entry - stop)

    def stats(self, days: int | None = None) -> dict:
        sql, params = "SELECT strategy, market, entry, stop, r FROM signal_trades", ()
        if days:
            sql += " WHERE closed >= ?"
            params = (time.time() - days * 86400,)
        out: dict = {}
        for row in self.store.query(sql, params):
            k = f"{row['strategy']} {row['market']}"
            n = self.net_r(float(row["r"]), float(row["entry"]), float(row["stop"]))
            o = out.setdefault(k, {"n": 0, "win": 0, "net_r": 0.0})
            o["n"] += 1
            o["win"] += n > 0
            o["net_r"] += n
        return out
