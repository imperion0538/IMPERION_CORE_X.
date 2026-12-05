"""Kâğıt işlem defteri (ileri test) — gürültü alanı momentumu. GERÇEK EMİR GÖNDERMEZ.

Her karar anında hedef pozisyon değişirse sanal giriş/çıkış karar mumunun kapanış fiyatından kaydedilir.
Net sonuç iki maliyet senaryosuyla raporlanır: maker %0,02 ve taker %0,05 (tek yön).
"""
from __future__ import annotations

import time

from .noise import NoiseDay
from .storage import Store

FEES = {"maker %0,02": 0.0002, "taker %0,05": 0.0005}


class PaperBook:
    def __init__(self, store: Store):
        self.store = store

    def _key(self, mk: str) -> str:
        return f"paper:{mk}"

    def state(self, mk: str) -> dict:
        return self.store.get(self._key(mk), {"pos": 0, "entry": None, "opened": None, "date": None})

    def update(self, day: NoiseDay) -> list[str]:
        """Kâğıt pozisyonu gürültü alanı kararıyla eşitle; değişiklik mesajlarını döndür."""
        mk = day.market
        st = self.state(mk)
        target = day.position if day.in_session else 0
        if day.date != st.get("date") and st["pos"] and not day.in_session:
            target = 0
        if target == st["pos"] or day.price is None:
            return []
        msgs = []
        px = day.price
        if st["pos"]:
            gross = st["pos"] * (px / st["entry"] - 1)
            self.store.exec("INSERT INTO paper_trades (id, market, direction, opened, closed, entry, exit, gross)"
                            " VALUES (?,?,?,?,?,?,?,?)",
                            (f"{mk}:{st['opened']}", mk, st["pos"], st["opened"], time.time(), st["entry"], px, gross))
            net = ", ".join(f"{n}: {(gross - 2 * f) * 100:+.2f}%" for n, f in FEES.items())
            msgs.append(f"📒 [kâğıt] {mk} {'LONG' if st['pos'] == 1 else 'SHORT'} kapandı @ {px:,.2f} · "
                        f"brüt {gross * 100:+.2f}% ({net})")
            st = {"pos": 0, "entry": None, "opened": None, "date": day.date}
        if target:
            st = {"pos": target, "entry": px, "opened": time.time(), "date": day.date}
            band = day.upper if target == 1 else day.lower
            msgs.append(f"📒 [kâğıt] {mk} {'LONG' if target == 1 else 'SHORT'} @ {px:,.2f} — fiyat gürültü alanının "
                        f"{'üstünde' if target == 1 else 'altında'} (bant {band:,.2f}, VWAP {day.vwap:,.2f}). "
                        f"Çıkış: fiyat {'max(bant, VWAP) altına' if target == 1 else 'min(bant, VWAP) üstüne'} "
                        "inerse veya 16:00 NY.")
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
            out[mk] = {"n": len(g), "win": (sum(1 for x in g if x > 0) / len(g)) if g else 0.0,
                       "gross": sum(g), **{n: sum(x - 2 * f for x in g) for n, f in FEES.items()}}
        return out
