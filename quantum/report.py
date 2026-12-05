"""Türkçe Telegram mesajları (HTML)."""
from __future__ import annotations

import html
import math
from datetime import datetime, timedelta, timezone

from .qengine import STATE_NAME_TR
from .strategy import Analysis, Setup

DEC = {"BTC": 0, "ETH": 2, "NASDAQ": 2, "GOLD": 2}
TR = timezone(timedelta(hours=3))


def px(market: str, p: float) -> str:
    d = DEC.get(market, 2)
    return f"{p:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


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


def model_name(state: str) -> str:
    return STATE_NAME_TR[state].split()[0]


def setup_msg(s: Setup) -> str:
    icon = "🟢" if s.direction == 1 else "🔴"
    m = s.market
    lines = [
        f"{icon} <b>{s.grade} {s.side} · {m}</b> — {model_name(s.state)}",
        f"<i>{tr_time()} TR · {s.session or 'seans dışı'}</i>",
        "",
        f"Giriş: <b>{px(m, s.entry)}</b>",
        f"Stop: <b>{px(m, s.stop)}</b>  (mesafe %{s.stop_pct:.2f})".replace(".", ",", 1),
    ]
    for k in range(3):
        lines.append(f"TP{k + 1}: <b>{px(m, s.tps[k])}</b>  {s.r_levels[k]:.2f}R  <i>{html.escape(s.tp_tags[k])}</i>")
    lines += [
        "Öneri: TP1'de kısmi kâr al, stopu girişe çek; TP2'de stopu TP1'e taşı.",
        "",
        "⚛️ <b>Kuantum ölçümü</b>",
        f"Senaryo olasılığı: {bar(s.prob)} {s.prob * 100:.0f}%",
    ]
    if s.ev_r is not None:
        lines.append(f"Analog evrenler ({s.samples}): beklenen <b>{s.ev_r:+.2f}R</b> · P(TP1) {s.p_tp1 * 100:.0f}%")
    else:
        lines.append("Analog evren sayısı yetersiz — beklenen değer ölçülemedi.")
    lines.append(f"Üst zaman: 1S {arrow(s.htf['1h'])} · 4S {arrow(s.htf['4h'])}")
    if s.checks:
        ok = lambda b: "✅" if b else "❌"  # noqa: E731
        lines.append(f"Onaylar: {ok(s.checks.get('htf'))} 1S+4S · {ok(s.checks.get('vwap'))} VWAP tarafı · "
                     f"{ok(s.checks.get('volz'))} Hacim Z ≥ 0,6")
    if s.warnings:
        lines += [""] + [f"⚠️ {html.escape(w)}" for w in s.warnings]
    lines += ["", "<i>Karar destek bilgisidir, yatırım tavsiyesi değildir. İşlem kararı senin.</i>"]
    return "\n".join(lines)


def bias(dirs: dict[str, float]) -> str:
    up = sum(1 for d in dirs.values() if d >= 0.15)
    dn = sum(1 for d in dirs.values() if d <= -0.15)
    if up == 3:
        return "Ana eğilim: <b>YUKARI</b> (3/3 zaman dilimi) — long kurulumlar öncelikli"
    if dn == 3:
        return "Ana eğilim: <b>AŞAĞI</b> (3/3 zaman dilimi) — short kurulumlar öncelikli"
    if up >= 2 and dn == 0:
        return "Ana eğilim: yukarı ağırlıklı"
    if dn >= 2 and up == 0:
        return "Ana eğilim: aşağı ağırlıklı"
    return "Ana eğilim: karışık — seçici ol, aralık işlemi"


def source_line(sources: list) -> str:
    used = [s for s in sources if s.in_last_bar]
    if not used:
        return "🔗 Veri: kaynak yok"
    names = sorted({s.name.split()[0] for s in used})
    backup = " · ⚠️ yedek kaynak (gecikmeli)" if any(s.backup for s in used) else ""
    return f"🔗 Veri: {len(used)} kaynak uzlaşısı ({', '.join(names)}){backup}"


def sources_msg(statuses: dict[str, list]) -> str:
    lines = ["🔗 <b>Veri kaynakları</b> — son kapanan 15 dk mum",
             "<i>✅ uzlaşıya dahil · ⏸ bu mumda kullanılmadı (bayat, sapma veya yedek) · ⛔ erişilemiyor · 💤 yedek</i>"]
    for key, sts in statuses.items():
        lines += ["", f"<b>{key}</b>"]
        for s in sts:
            if s.ok:
                icon = "✅" if s.in_last_bar else "⏸"
                basis = f" · baz {s.basis_pct:+.2f}%".replace(".", ",") if abs(s.basis_pct) >= 0.005 else ""
                lines.append(f"{icon} {html.escape(s.name)} — {px(key, s.last_c)}{basis}")
            elif s.backup and not s.error:
                lines.append(f"💤 {html.escape(s.name)} — yedek (gecikmeli, kullanılmıyor)")
            else:
                lines.append(f"⛔ {html.escape(s.name)} — {html.escape(s.error or 'hata')}")
    lines += ["", "<i>Fiyat = kaynakların medyanı (seviye ilk kaynağa göre baz düzeltmeli). "
                  "Nasdaq/Altın yalnız CME saatlerinde mum üretir.</i>"]
    return "\n".join(lines)


def analysis_msg(a: Analysis, compact: bool = False) -> str:
    m = a.market.key
    f = a.f15
    lines = [f"📊 <b>{a.market.label}</b> — <b>{px(m, a.price)}</b> ({pct(a.change_24h)} 24s)"]
    if a.sources:
        lines.append(source_line(a.sources))
    if not a.live:
        lines.append("⏸ Piyasa kapalı / son mum eski — kurulum üretilmez.")
    lines += [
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
            lines.append("⚛️ Belirgin senaryo yok — tetik bekle")
        best = next((s for s in a.setups if s.grade in ("A+", "A")), None)
        if best:
            lines.append(f"🎯 {best.grade} {best.side} {model_name(best.state)} @ {px(m, best.entry)}")
        lines.append(f"Tetik: ↑ {px(m, a.break_up)} · ↓ {px(m, a.break_down)}")
        return "\n".join(lines)
    lines += ["", "⚛️ <b>Süperpozisyon</b> (Born olasılıkları)"]
    shown = 0
    for s, p in a.qstate.ranked():
        if p < 0.03 or shown >= 4:
            continue
        lines.append(f"{bar(p)} {p * 100:4.0f}%  {STATE_NAME_TR[s]}")
        shown += 1
    lines.append(f"{bar(a.qstate.vacuum)} {a.qstate.vacuum * 100:4.0f}%  Kurulum yok (bekle)")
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
    good = [s for s in a.setups if s.grade in ("A+", "A")]
    if good:
        lines += ["", "🎯 <b>Aktif kurulum</b>"]
        for s in good[:2]:
            lines.append(f"• {s.grade} {s.side} {model_name(s.state)} — giriş {px(m, s.entry)}, "
                         f"stop {px(m, s.stop)}, TP1 {px(m, s.tps[0])}")
    else:
        lines += ["", "🎯 Aktif A+/A kurulum yok."]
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


def trend_line(st) -> str:
    if st is None:
        return "veri yetersiz"
    icon = "🟢" if st.signal >= 0.75 else "🟡" if st.signal > 0 else "⚪" if st.signal == 0 else "🔴"
    return f"{icon} {st.label} · önerilen maruziyet %{st.exposure * 100:.0f}"


def trend_msg(states: dict) -> str:
    from .trend import BACKTEST, LOOKBACKS, ROLE
    lines = ["📈 <b>Uzun vadeli trend</b> (günlük kapanış, long/nakit)",
             "<i>Kural: 20/50/100/200 günlük ortalamaların işaret ortalaması · %20 hedef oynaklık · "
             "pozisyon günlerce taşınır.</i>"]
    for mk, st in states.items():
        lines.append("")
        if st is None or isinstance(st, Exception):
            lines.append(f"<b>{mk}</b> — veri alınamadı")
            continue
        smas = " ".join(f"{n}{'↑' if st.above[n] else '↓'}" for n in LOOKBACKS)
        lines += [f"<b>{mk}</b> ({ROLE[mk]}) — {px(mk, st.close)} · {st.date}",
                  f"{trend_line(st)}",
                  f"Ortalamalar: {smas} · oynaklık %{st.vol * 100:.0f}",
                  f"<i>Geçmiş test: {BACKTEST[mk]}</i>"]
    lines += ["", "<i>Maruziyet = sermayenin oranı (ör. %35 → 10.000 $ için 3.500 $ pozisyon). Sinyal düşünce "
                  "pozisyon azaltılır / kapatılır. Kripto için alfa, Nasdaq/altın için düşüş koruması.</i>"]
    return "\n".join(lines)


def noise_line(day) -> str:
    if day is None:
        return "hesaplanmadı"
    if not day.ready:
        return "geçmiş birikiyor (14 seans gerekir)"
    if day.open is None:
        return "NY seansı henüz açılmadı (09:30 NY)"
    pos = {1: "🟢 LONG", -1: "🔴 SHORT", 0: "⚪ pozisyon yok"}[day.position]
    s = f"{pos} · bant {day.lower:,.2f} – {day.upper:,.2f} · VWAP {day.vwap:,.2f}" if day.upper else pos
    return s


def _hm_tr(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, TR).strftime("%H:%M")


def _local_tr(tz: str, h: int, m: int) -> str:
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo(tz))
    return now.replace(hour=h, minute=m, second=0, microsecond=0).astimezone(TR).strftime("%H:%M")


def _cost() -> str:
    from .paper import cost_label
    return cost_label()


def orb_plan_msg(o) -> str:
    risk = (o.hi - o.lo) / o.hi * 100
    return (f"⏱ <b>DENEME · LONDRA KIRILIMI · {o.market}</b>\n"
            f"Açılış aralığı (08:00–08:15 Londra): {px(o.market, o.lo)} – {px(o.market, o.hi)} "
            f"(genişlik %{risk:.2f})\n"
            f"🟢 LONG: {px(o.market, o.hi)} üstüne çıkarsa gir · stop {px(o.market, o.lo)}\n"
            f"🔴 SHORT: {px(o.market, o.lo)} altına inerse gir · stop {px(o.market, o.hi)}\n"
            f"İlk tetiklenen geçerli, diğerini iptal et. Giriş penceresi TR {_hm_tr(o.window_end_ms)}'e kadar. "
            f"Hedef yok; stop olmazsa TR {_hm_tr(o.close_ms)}'de (16:30 Londra) kapat.\n"
            f"<i>Test: son test +0,34R/işlem (%0,01/yön), kazanma ~%20 — kâr az sayıdaki büyük günden gelir. "
            f"Deneme: canlıda ölçülüyor. Bot emir vermez.</i>")


def orb_entry_msg(o) -> str:
    side = "🟢 LONG" if o.direction == 1 else "🔴 SHORT"
    return (f"🚀 <b>DENEME · LONDRA KIRILIMI · {o.market} {side} TETİKLENDİ</b>\n"
            f"Giriş {px(o.market, o.entry)} · stop {px(o.market, o.stop)} · hedef yok\n"
            f"Kapanış: stop olmazsa TR {_hm_tr(o.close_ms)} (16:30 Londra).")


def orb_end_msg(o, net_r: float) -> str:
    icon = "✅" if net_r > 0 else "❌"
    why = "stop" if o.status == "stop" else "16:30 Londra kapanışı"
    return (f"{icon} <b>DENEME · LONDRA KIRILIMI · {o.market} kapandı</b> ({why})\n"
            f"Giriş {px(o.market, o.entry)} → çıkış {px(o.market, o.exit)} · brüt {o.r:+.2f}R · "
            f"net {net_r:+.2f}R ({_cost()})")


def orb_cancel_msg(o) -> str:
    why = "aynı mumda iki yön de kırıldı" if o.status == "iptal" else "giriş penceresinde kırılım olmadı"
    return f"➖ <b>DENEME · LONDRA KIRILIMI · {o.market}</b>: bugün işlem yok ({why}). Bekleyen emirleri iptal et."


def funding_entry_msg(mk: str, s: dict) -> str:
    side = "🟢 LONG" if s["direction"] == 1 else "🔴 SHORT"
    crowd = "longlar aşırı kalabalık (fonlama çok yüksek)" if s["direction"] == -1 else \
        "shortlar aşırı kalabalık (fonlama çok düşük)"
    return (f"🧲 <b>DENEME · FONLAMA AŞIRILIĞI · {mk} {side}</b>\n"
            f"Giriş ≈ {px(mk, s['entry'])} · stop {px(mk, s['stop'])} · hedef {px(mk, s['target'])} (2R)\n"
            f"Neden: {crowd} — 24s ortalama fonlama son 30 günün %{s['rank'] * 100:.0f} diliminde.\n"
            f"En geç 24 saat sonra (TR {_hm_tr(s['end_ms'])}) kapat.\n"
            f"<i>Doğrulama yalnız 44 işlem (+0,46R, %0,01/yön): umut verici, kanıt değil. Bot emir vermez.</i>")


def funding_end_msg(mk: str, tr: dict, res: dict, net_r: float) -> str:
    icon = "✅" if net_r > 0 else "❌"
    return (f"{icon} <b>DENEME · FONLAMA · {mk} kapandı</b> ({res['why']})\n"
            f"Giriş {px(mk, tr['entry'])} → çıkış {px(mk, res['exit'])} · brüt {res['r']:+.2f}R · "
            f"net {net_r:+.2f}R ({_cost()})")


def funding_line(mk: str, f: dict) -> str:
    rank = f.get("rank")
    r = f"fonlama sırası %{rank * 100:.0f}" if rank is not None else "fonlama verisi yok"
    zone = ""
    if rank is not None:
        zone = " → SHORT bölgesi" if rank >= 0.95 else " → LONG bölgesi" if rank <= 0.05 else " (nötr; sinyal ≥%95 / ≤%5)"
    op = f.get("open")
    if op:
        zone += (f" · AÇIK {'LONG' if op['direction'] == 1 else 'SHORT'} {px(mk, op['entry'])}, "
                 f"stop {px(mk, op['stop'])}, hedef {px(mk, op['target'])}")
    return r + zone


def orb_line(o) -> str:
    if o is None:
        return "hesaplanmadı"
    if o.hi is None:
        return "aralık bekleniyor (08:00–08:15 Londra)"
    rng = f"aralık {px(o.market, o.lo)} – {px(o.market, o.hi)}"
    st = {"emir": "bekleyen emir", "aktif": f"AÇIK {'LONG' if o.direction == 1 else 'SHORT'} @ {px(o.market, o.entry or 0)}",
          "stop": f"stop oldu ({o.r:+.2f}R)" if o.r is not None else "stop",
          "kapandi": f"kapandı ({o.r:+.2f}R)" if o.r is not None else "kapandı",
          "iptal": "iptal (iki yön)", "pencere": "kırılım olmadı"}.get(o.status, o.status)
    return f"{rng} · {st}"


def day_schedule_msg(funding: dict) -> str:
    return "\n".join([
        "⚡ <b>Bugünün gün içi sinyal takvimi</b> (TR saati)",
        f"• {_local_tr('Europe/London', 8, 15)} — BTC Londra kırılımı: aralık belli olur, bekleyen emir seviyeleri gelir "
        f"(deneme; giriş {_local_tr('Europe/London', 11, 15)}'e kadar, kapanış {_local_tr('Europe/London', 16, 30)})",
        f"• {_local_tr('America/New_York', 9, 30)}–{_local_tr('America/New_York', 16, 0)} — BTC/ETH gürültü alanı "
        "momentumu: yarım saatte bir karar, giriş/çıkış sinyali",
    ] + ([f"• {_local_tr('America/New_York', 9, 45)} — fonlama aşırılığı kontrolü (deneme)"] if funding else []) + [f"  {mk}: {funding_line(mk, f)}" for mk, f in funding.items()])


def _row_pct(x: dict) -> str:
    if not x.get("n"):
        return "—"
    return f"{x['n']} işlem · %{x['win'] * 100:.0f} kazanan · brüt {x['gross'] * 100:+.1f}% · net {x['net'] * 100:+.1f}%"


def _row_r(x: dict | None) -> str:
    if not x or not x.get("n"):
        return "—"
    return f"{x['n']} işlem · %{x['win'] / x['n'] * 100:.0f} kazanan · net {x['net_r']:+.2f}R"


def daytrade_msg(days: dict, orb: dict, funding: dict, stats: dict, stats_all: dict,
                 lstats: dict, lstats_all: dict) -> str:
    lines = [f"⚡ <b>Gün içi sinyaller</b> · net hesap {_cost()}", "",
             "<b>1) Gürültü alanı momentumu</b> — BTC/ETH, NY seansı 09:30–16:00 NY",
             "<i>Test (2023–2026, %0,01/yön): ETH yıllık +%21,5 Sharpe 1,0 · BTC +%5,7 Sharpe 0,4.</i>"]
    for mk, d in days.items():
        lines.append(f"<b>{mk}</b>: {noise_line(d)}")
        if d and d.position and d.upper:
            lvl = max(d.upper, d.vwap) if d.position == 1 else min(d.lower, d.vwap)
            lines.append(f"   giriş {d.entry:,.2f} · çıkış seviyesi (30 dk kapanış) {lvl:,.2f}")
        if d and d.trades:
            lines.append("   bugün: " + " · ".join(f"{'L' if t['d'] == 1 else 'S'} {t['ret'] * 100:+.2f}%"
                                                  for t in d.trades))
    for mk in stats_all:
        lines.append(f"{mk} 30 gün: {_row_pct(stats.get(mk, {}))} | tümü: {_row_pct(stats_all[mk])}")
    lines += ["", "<b>2) Londra açılış kırılımı</b> — BTC (deneme)"]
    for mk, o in orb.items():
        lines.append(f"<b>{mk}</b>: {orb_line(o)}")
    if funding:
        lines += ["", "<b>3) Fonlama aşırılığı</b> — BTC/ETH, ters yön (deneme)"]
    lines += [f"<b>{mk}</b>: {funding_line(mk, f)}" for mk, f in funding.items()]
    keys = sorted(set(lstats_all))
    if keys:
        lines += ["", "<b>Deneme sonuçları</b> (30 gün | tümü)"]
        lines += [f"{k}: {_row_r(lstats.get(k))} | {_row_r(lstats_all[k])}" for k in keys]
    lines += ["", "<i>Bot emir vermez; sonuçlar sinyal fiyatlarından sanal hesaplanır.</i>"]
    return "\n".join(lines)


HELP_MSG = """⚛️ <b>IMPERION QUANTUM</b> — BTC · ETH · NASDAQ · GOLD

/analiz [btc|eth|nasdaq|gold] — derin analiz (boş: dördü kısa)
/kurulum — şu anki A+/A kurulumlar (doğrulanmadı, bilgi amaçlı)
/plan — günün piyasa planı
/istatistik — strateji laboratuvarı (gerçek sonuçlar)
/agirlik — öğrenilmiş model ağırlıkları
/kaynak — veri kaynaklarının anlık durumu
/gun — gün içi sinyaller: momentum, Londra kırılımı, fonlama + sonuçlar
/trend — uzun vadeli trend (bilgi amaçlı, bildirim yok)
/sessiz · /aktif — anlık kurulum bildirimlerini kapat / aç
/yardim — bu mesaj

Gün içi sinyaller otomatik gelir: BTC/ETH gürültü alanı momentumu (NY seansı), deneme olarak BTC Londra kırılımı.
Notlar: A+/A kurulum kuralı geçmiş testte kanıtlanmadı; anlık bildirimi varsayılan kapalı. Bot emir vermez."""
