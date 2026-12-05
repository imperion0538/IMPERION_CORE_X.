"""Risk katmanı: E8 kuralları, dinamik risk kademesi, lot hesabı, devre kesiciler.

Sistem EMİR GÖNDERMEZ. Yalnızca kurulum + lot + stop/TP planı önerir; kararı kullanıcı verir.
Hesap durumu kullanıcı tarafından Telegram'dan (/equity, /pnl, /islem) güncellenir.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .config import E8, RISK_TIERS, SESSIONS_UTC


@dataclass
class AccountState:
    equity: float = 200000.0
    day_start_balance: float = 200000.0
    day_pnl: float = 0.0
    week_pnl: float = 0.0
    trades_today: int = 0
    losses_in_row: int = 0
    open_risk: float = 0.0
    open_positions: int = 0
    day_key: str = ""
    week_key: str = ""
    updated: str = ""

    def roll(self, now: datetime | None = None) -> bool:
        """UTC gün/hafta değişiminde sayaçları sıfırla. Değişim olduysa True."""
        now = now or datetime.now(timezone.utc)
        dk = now.strftime("%Y-%m-%d")
        wk = now.strftime("%G-W%V")
        changed = False
        if dk != self.day_key:
            self.day_key = dk
            self.day_start_balance = self.equity
            self.day_pnl = 0.0
            self.trades_today = 0
            self.losses_in_row = 0
            changed = True
        if wk != self.week_key:
            self.week_key = wk
            self.week_pnl = 0.0
            changed = True
        return changed


@dataclass
class Tier:
    risk_per_trade: float
    max_open_risk: float
    a_plus_only: bool
    halted: bool
    label: str


def tier_for(equity: float) -> Tier:
    for floor, risk, open_risk, aplus in RISK_TIERS:
        if equity >= floor:
            f = f"${floor:,.0f}".replace(",", ".")
            lbl = f"≥ {f}" if floor == RISK_TIERS[0][0] else f"{f}+"
            return Tier(risk, open_risk, aplus, False, lbl)
    return Tier(0.0, 0.0, True, True, "< $185.000 — İŞLEM DURDU")


@dataclass
class Gate:
    allowed: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def daily_floor(acc: AccountState) -> float:
    return acc.day_start_balance * (1 - E8["daily_loss_pct"] / 100)


def gate(acc: AccountState, grade: str, new_risk: float, max_profit: float) -> Gate:
    """Yeni bir işlemin kurallara uygun olup olmadığını kontrol et."""
    g = Gate(True)
    t = tier_for(acc.equity)
    if t.halted:
        g.reasons.append("Öz sermaye $185.000 altında: işlem durdu, 2 gün ara + sistem gözden geçirme.")
    if t.a_plus_only and grade != "A+":
        g.reasons.append("Bu kademede yalnız A+ kurulum alınır.")
    if acc.day_pnl <= E8["daily_force_close"]:
        g.reasons.append(f"Günlük K/Z {acc.day_pnl:+,.0f}$ ≤ −2.500$: tüm pozisyonlar kapatılmalı, gün bitti.")
    elif acc.day_pnl <= E8["daily_no_new_trade"]:
        g.reasons.append(f"Günlük K/Z {acc.day_pnl:+,.0f}$ ≤ −1.500$: bugün yeni işlem yok.")
    if acc.day_pnl >= E8["daily_profit_close"]:
        g.reasons.append(f"Günlük kâr {acc.day_pnl:+,.0f}$ ≥ +3.000$: gün kapandı.")
    if acc.losses_in_row >= 2:
        g.reasons.append("Art arda 2 zarar: bugün yeni işlem yok.")
    if acc.trades_today >= E8["max_trades_per_day"]:
        g.reasons.append("Günlük 3 işlem hakkı doldu.")
    if acc.week_pnl <= E8["weekly_stop"]:
        g.reasons.append(f"Haftalık K/Z {acc.week_pnl:+,.0f}$ ≤ −4.000$: hafta kapandı.")
    if acc.open_positions >= E8["max_open_positions"]:
        g.reasons.append("Aynı anda en fazla 2 pozisyon kuralı dolu.")
    if acc.open_risk + new_risk > t.max_open_risk + 1e-6:
        g.reasons.append(f"Açık risk ${acc.open_risk:,.0f} + yeni ${new_risk:,.0f} > kademe sınırı ${t.max_open_risk:,.0f}.")
    # E8 günlük limitine mesafe — tüm stoplar çalışsa bile tabana değmemeli
    room = acc.equity - acc.open_risk - new_risk - daily_floor(acc)
    if room < 1000:
        g.reasons.append(f"Tüm stoplar çalışırsa E8 günlük tabanına ${room:,.0f} kalır (< $1.000 güvenlik payı).")
    if acc.equity - acc.open_risk - new_risk < E8["floor"] + 5000:
        g.reasons.append("Statik taban ($180.000) güvenlik payı ($5.000) korunamıyor.")
    if acc.day_pnl + max_profit > E8["daily_profit_close"]:
        g.warnings.append("Tüm TP'ler dolarsa günlük kâr +3.000$'ı aşar: TP3/TP2 daraltıldı veya kısmi kâr al.")
    g.allowed = not g.reasons
    return g


def lot_size(risk_usd: float, entry: float, stop: float, sz_decimals: int, equity: float,
             max_lev: float = E8["max_leverage"]) -> tuple[float, float, float]:
    """(lot, gerçek risk $, kaldıraç). E8/Hyperliquid: 1 lot = 1 birim, $1/puan."""
    dist = abs(entry - stop)
    if dist <= 0 or risk_usd <= 0:
        return 0.0, 0.0, 0.0
    step = 10 ** (-sz_decimals)
    qty = math.floor(risk_usd / dist / step + 1e-9) * step
    lev = qty * entry / equity if equity else 0
    if lev > max_lev:
        qty = math.floor(max_lev * equity / entry / step + 1e-9) * step
        lev = qty * entry / equity
    qty = round(qty, sz_decimals)
    return qty, qty * dist, lev


def split_lots(qty: float, sz_decimals: int, split=E8["tp_split"]) -> list[float]:
    step = 10 ** (-sz_decimals)
    a = math.floor(qty * split[0] / step + 1e-9) * step
    b = math.floor(qty * split[1] / step + 1e-9) * step
    c = qty - a - b
    return [round(a, sz_decimals), round(b, sz_decimals), round(max(c, 0), sz_decimals)]


def session_now(now: datetime | None = None) -> str | None:
    now = now or datetime.now(timezone.utc)
    m = now.hour * 60 + now.minute
    for name, ((h1, m1), (h2, m2)) in SESSIONS_UTC.items():
        if h1 * 60 + m1 <= m < h2 * 60 + m2:
            return name
    return None


def in_trade_session(now: datetime | None = None) -> bool:
    return session_now(now) in ("Londra", "New York")
