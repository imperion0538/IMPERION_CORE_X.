"""Türkçe Telegram mesajları (HTML)."""
from __future__ import annotations

import html
import math
from datetime import datetime, timedelta, timezone

from . import risk
from .config import E8
from .qengine import STATE_NAME_TR
from .strategy import Analysis, Setup

DEC = {"BTC": 0, "ETH": 2, "NASDAQ": 1, "GOLD": 1}
TR = timezone(timedelta(hours=3))


def px(market: str, p: float) -> str:
    d = DEC.get(market, 2)
    return f"{p:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def usd(x: float, sign: bool = False) -> str:
    s = f"{abs(x):,.0f}".replace(",", ".")
    if sign:
        return ("+" if x >= 0 else "−") + "$" + s
    return ("−" if x < 0 else "") + "$" + s


def pct(x: float) -> str:
    return f"{x:+.2f}%".replace(".", ",")


def arrow(d: float) -> str:
    if d >= 0.5:
        return "⬆️ güçlü"
    if d >= 0.15:
        return "↗️"
    if d <= -0.5:
        return "⬇️ güçlü"
    if d <= -0.15:
        return "↘️"
    return "➡️ nötr"


def bar(p: float, width: int = 10) -> str:
    k = max(0, min(width, round(p * width)))
    return "█" * k + "░" * (width - k)


def tr_time(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts or datetime.now().timestamp(), TR).strftime("%d.%m %H:%M")


def setup_msg(s: Setup) -> str:
    icon = "🟢" if s.direction == 1 else "🔴"
    m = s.market
    lines = [
        f"{icon} <b>{s.grade} {s.side} · {m}</b> — {STATE_NAME_TR[s.state].split()[0]}",
        f"<i>{tr_time()} TR · {s.session or 'seans dışı'}</i>",
        "",
        f"Giriş (limit): <b>{px(m, s.entry)}</b>",
        f"Stop: <b>{px(m, s.stop)}</b>  (−1R = {usd(s.risk_usd)})",
    ]
    pcts = ["%50", "%40", "%10"]
    for k in range(3):
        lines.append(f"TP{k + 1}: <b>{px(m, s.tps[k])}</b>  {s.r_levels[k]:.2f}R · {pcts[k]} · {s.lots[k]} lot"
                     f"  <i>{html.escape(s.tp_tags[k])}</i>")
    lines += [
        f"Toplam: <b>{s.lot} lot</b> · kaldıraç {s.leverage:.1f}x · azami kâr {usd(s.max_profit)}",
        "Yönetim: TP1 → stop girişe, TP2 → stop TP1'e.",
        "",
        "⚛️ <b>Kuantum ölçümü</b>",
        f"Durum olasılığı: {bar(s.prob)} {s.prob * 100:.0f}%",
    ]
    if s.ev_r is not None:
        lines.append(f"Analog evrenler ({s.samples}): EV <b>{s.ev_r:+.2f}R</b> · P(TP1) {s.p_tp1 * 100:.0f}%")
    else:
        lines.append("Analog evren sayısı yetersiz — EV ölçülemedi.")
    lines.append(f"Üst zaman: 1S {arrow(s.htf['1h'])} · 4S {arrow(s.htf['4h'])}")
    if s.checks:
        ok = lambda b: "✅" if b else "❌"  # noqa: E731
        lines.append(f"Onaylar: {ok(s.checks.get('htf'))} 1S+4S · {ok(s.checks.get('vwap'))} VWAP tarafı · "
                     f"{ok(s.checks.get('volz'))} Hacim Z ≥ 0,6")
    if s.reasons:
        lines += ["", "⛔ <b>KURAL ENGELİ — bu işlemi ALMA</b>"] + [f"• {html.escape(r)}" for r in s.reasons]
    if s.warnings:
        lines += [""] + [f"⚠️ {html.escape(w)}" for w in s.warnings]
    lines += ["", "<i>Sistem emir göndermez; karar ve onay senin.</i>"]
    return "\n".join(lines)


def bias(dirs: dict[str, float]) -> str:
    up = sum(1 for d in dirs.values() if d >= 0.15)
    dn = sum(1 for d in dirs.values() if d <= -0.15)
    if up == 3:
        return "Ana eğilim: <b>YUKARI</b> (3/3 zaman dilimi) — yalnız long kurulumlar öncelikli"
    if dn == 3:
        return "Ana eğilim: <b>AŞAĞI</b> (3/3 zaman dilimi) — yalnız short kurulumlar öncelikli"
    if up >= 2 and dn == 0:
        return "Ana eğilim: yukarı ağırlıklı"
    if dn >= 2 and up == 0:
        return "Ana eğilim: aşağı ağırlıklı"
    return "Ana eğilim: karışık — seçici ol, aralık işlemi"


def analysis_msg(a: Analysis, compact: bool = False) -> str:
    m = a.market.key
    f = a.f15
    lines = [
        f"📊 <b>{a.market.label}</b> — <b>{px(m, a.price)}</b> ({pct(a.change_24h)} 24s)",
        f"Yön: 15m {arrow(a.dirs['15m'])} · 1S {arrow(a.dirs['1h'])} · 4S {arrow(a.dirs['4h'])}",
        bias(a.dirs),
        f"Isı {f['heat']:.0f} · Z {f['z']:+.2f} · ER {f['er']:.2f} · CTO {f['cto']:+.0f} · Hacim Z {f['vol_z']:+.1f}",
        f"VWAP {px(m, f['vwap'])} — fiyat {'üstünde ↑' if a.price > f['vwap'] else 'altında ↓'}"
        + (f" · Senaryo dağınıklığı (entropi) %{a.qstate.entropy * 100:.0f}" if a.qstate.vacuum < 0.9 else ""),
    ]
    if compact:
        top = [(s, p) for s, p in a.qstate.ranked() if p >= 0.05][:2]
        if top:
            lines.append("⚛️ " + " · ".join(f"{STATE_NAME_TR[s]} {p * 100:.0f}%" for s, p in top))
        else:
            lines.append("⚛️ Belirgin senaryo yok (belirsizlik yüksek)")
        best = next((s for s in a.setups if s.grade in ("A+", "A")), None)
        if best:
            lines.append(f"🎯 {best.grade} {best.side} {STATE_NAME_TR[best.state].split()[0]} @ {px(m, best.entry)}"
                         + ("" if best.allowed else " — ⛔ kural engeli"))
        lines.append(f"Tetik: ↑ {px(m, a.break_up)} · ↓ {px(m, a.break_down)}")
        return "\n".join(lines)
    lines += ["", "⚛️ <b>Süperpozisyon</b> (Born olasılıkları)"]
    shown = 0
    for s, p in a.qstate.ranked():
        if p < 0.03 or shown >= 4:
            continue
        lines.append(f"{bar(p)} {p * 100:4.0f}%  {STATE_NAME_TR[s]}")
        shown += 1
    lines.append(f"{bar(a.qstate.vacuum)} {a.qstate.vacuum * 100:4.0f}%  Belirsizlik (kurulum yok)")
    lines += ["", "💧 <b>Likidite</b>"]
    for lv in a.levels_above[:3][::-1]:
        lines.append(f"  ▲ {px(m, lv.price)}  <i>{html.escape(lv.kind)}</i>")
    lines.append(f"  ● {px(m, a.price)}  fiyat")
    for lv in a.levels_below[:3]:
        lines.append(f"  ▼ {px(m, lv.price)}  <i>{html.escape(lv.kind)}</i>")
    if a.sweep[0]:
        lines.append(f"  ⚡ Son mumlarda {a.sweep[0].lower()} süpürmesi: {px(m, a.sweep[1])}")
    lines += ["", "🧭 <b>Koşullu senaryolar</b>",
              f"• LONG: 15m {px(m, a.break_up)} üstünde hacimli kapanış → KIRILIM long adayı",
              f"• SHORT: 15m {px(m, a.break_down)} altında hacimli kapanış → KIRILIM short adayı",
              "• Arada: aralık içi — tetik bekle, işlem zorlama."]
    if a.ctx:
        oi = a.ctx.open_interest * a.price
        oi_s = f"{oi / 1e9:.2f} Mr$" if oi >= 1e9 else f"{oi / 1e6:.0f} M$"
        lines += ["", f"Funding {a.ctx.funding * 100:+.4f}%/saat · OI {oi_s.replace('.', ',')}"]
    good = [s for s in a.setups if s.grade in ("A+", "A")]
    if good:
        lines += ["", "🎯 <b>Aktif kurulum</b>"]
        for s in good[:2]:
            lines.append(f"• {s.grade} {s.side} {STATE_NAME_TR[s.state].split()[0]} — giriş {px(m, s.entry)}, "
                         f"stop {px(m, s.stop)}, TP1 {px(m, s.tps[0])}" + ("" if s.allowed else " ⛔"))
    else:
        lines += ["", "🎯 Aktif A+/A kurulum yok."]
    return "\n".join(lines)


def compass(acc: risk.AccountState) -> list[str]:
    """Pusula: hesabın durumuna göre bugün ne yapılmalı."""
    t = risk.tier_for(acc.equity)
    floor = risk.daily_floor(acc)
    out = []
    if t.halted:
        out.append("🛑 Öz sermaye $185.000 altında. İşlem yok, 2 gün ara, sistemi gözden geçir.")
    elif acc.day_pnl <= E8["daily_force_close"]:
        out.append("🛑 Günlük −$2.500 aşıldı: tüm pozisyonları kapat, ekranı kapat. Yarın yeni gün.")
    elif acc.day_pnl <= E8["daily_no_new_trade"]:
        out.append("🟠 Günlük −$1.500: bugün yeni işlem yok. Açıkları yalnız planına göre yönet.")
    elif acc.losses_in_row >= 2:
        out.append("🟠 Art arda 2 zarar: bugün dur. İntikam işlemi yok.")
    elif acc.day_pnl >= E8["daily_profit_close"]:
        out.append("🟢 Günlük +$3.000: gün tamam. Pozisyonları kapat, kârı koru.")
    elif acc.trades_today >= E8["max_trades_per_day"]:
        out.append("🟡 3 işlem hakkı doldu. Bugün izle, öğren.")
    else:
        left = E8["max_trades_per_day"] - acc.trades_today
        out.append(f"🟢 İşlem yapılabilir: {left} hak · işlem riski {usd(t.risk_per_trade)} · yalnız "
                   + ("A+" if t.a_plus_only else "A+/A") + " kurulum.")
    out.append(f"E8 günlük taban ≈ {usd(floor)} · mesafe {usd(acc.equity - floor)}")
    out.append(f"Statik taban $180.000 · mesafe {usd(acc.equity - E8['floor'])} · hedefe {usd(E8['target'] - acc.equity)}")
    return out


def account_msg(acc: risk.AccountState) -> str:
    t = risk.tier_for(acc.equity)
    lines = [
        "🏦 <b>E8 hesap durumu</b> (senin girdiğin verilerle)",
        f"Öz sermaye: <b>{usd(acc.equity)}</b> · gün başı {usd(acc.day_start_balance)}",
        f"Bugün: {usd(acc.day_pnl, True)} · hafta: {usd(acc.week_pnl, True)}",
        f"İşlem: {acc.trades_today}/3 · art arda zarar: {acc.losses_in_row} · açık risk {usd(acc.open_risk)}"
        f" ({acc.open_positions} poz.)",
        f"Risk kademesi: {t.label} → işlem başı <b>{usd(t.risk_per_trade)}</b>, toplam açık {usd(t.max_open_risk)}",
        "",
        "🧭 <b>Pusula</b>",
    ] + compass(acc)
    if acc.updated:
        lines.append(f"<i>Son güncelleme: {acc.updated}</i>")
    return "\n".join(lines)


def stats_msg(st: dict, title: str = "Strateji laboratuvarı") -> str:
    def row(name: str, d: dict) -> str:
        if not d.get("n"):
            return f"{name}: —"
        pf = "∞" if math.isinf(d["pf"]) else f"{d['pf']:.2f}"
        return f"{name}: {d['n']} · %{d['win'] * 100:.0f} · ort {d['avg_r']:+.2f}R · Σ {d['sum_r']:+.1f}R · PF {pf}"
    lines = [f"🧪 <b>{title}</b>", "<i>Tüm kurulumlar (gönderilmeyen B'ler dahil) gerçek fiyatla çözülür.</i>", "",
             row("Tümü", st["all"]), row("Gönderilenler", st["alerted"]), "", "<b>Nota göre</b>"]
    lines += [row(g, d) for g, d in st["by_grade"].items()]
    lines += ["", "<b>Modele göre</b>"]
    lines += [row(STATE_NAME_TR[s], d) for s, d in st["by_state"].items() if d.get("n")]
    lines += ["", "<b>Piyasaya göre</b>"]
    lines += [row(m, d) for m, d in st["by_market"].items()]
    return "\n".join(lines)


def priors_msg(pr: dict[str, dict[str, float]]) -> str:
    if not pr:
        return "Öğrenilmiş ağırlık yok — yeterli kapanmış kurulum birikince oluşur."
    lines = ["⚖️ <b>Öğrenilmiş model ağırlıkları</b> (1,00 = nötr)"]
    for mk, d in pr.items():
        parts = [f"{STATE_NAME_TR[s].replace(' LONG', ' L').replace(' SHORT', ' S')} {v:.2f}"
                 for s, v in sorted(d.items())]
        lines.append(f"{mk}: " + " · ".join(parts))
    return "\n".join(lines)


RULES_MSG = """📜 <b>E8 kural seti</b> (SIM-MWHMN9IDF943 · $200K)

<b>E8 sabit:</b> taban $180.000 · günlük %2,5 (~$5.000) · günlük kâr tavanı $4.000 · hedef $220.000

<b>Devre kesiciler</b>
• −$1.500 → bugün yeni işlem yok
• −$2.500 → tüm pozisyonları kapat, gün biter
• +$3.000 → tüm pozisyonları kapat, gün biter
• Art arda 2 zarar → gün biter · günde en fazla 3 işlem
• Haftalık −$4.000 → hafta biter

<b>Dinamik risk</b> (öz sermaye → işlem riski / toplam açık)
• ≥ $200K → $750 / $1.500
• $195–200K → $500 / $1.000
• $190–195K → $300 / $600
• $185–190K → $200 / $400 (yalnız A+)
• &lt; $185K → işlem durur

<b>İşlem</b>
• En fazla 2 açık pozisyon · kaldıraç ≤ 5x · stopsuz işlem yok
• 1 stop + 3 TP: %50 / %40 / %10 · TP1 ≥ 1,5R
• TP1 → stop girişe · TP2 → stop TP1'e
• Yalnız A+/A · Londra 07–11 / NY 12:30–17 UTC · haber ±30 dk yok
• Zarardaki pozisyona ekleme yok

<i>Sistem emir göndermez. Pozisyonu sen açarsın.</i>"""

HELP_MSG = """⚛️ <b>IMPERION QUANTUM</b> — komutlar

/analiz [btc|eth|nasdaq|gold] — derin analiz (boş: dördü kısa)
/kurulum — aktif A+/A kurulumlar
/plan — günlük plan + pusula
/hesap — hesap durumu ve pusula
/equity 196262 — öz sermayeyi gir
/pnl -1200 — bugünkü K/Z'yi gir
/islem +850 — kapanan işlemin sonucunu gir (sayaçlar güncellenir)
/acik 2 1000 — açık pozisyon sayısı ve toplam açık risk ($)
/istatistik — strateji laboratuvarı
/agirlik — öğrenilmiş model ağırlıkları
/kurallar — E8 kural seti
/sessiz · /aktif — anlık sinyal bildirimlerini kapat / aç
/yardim — bu mesaj"""
