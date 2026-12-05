"""IMPERION QUANTUM — merkezi ayarlar (ortam değişkenleri)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


VENUE_TR = {"coinbase": "Coinbase", "binance": "Binance", "okx": "OKX", "bybit": "Bybit",
            "hyperliquid": "Hyperliquid", "gemini": "Gemini", "yahoo": "Yahoo"}


@dataclass(frozen=True)
class Feed:
    venue: str           # coinbase | binance | okx | bybit | hyperliquid | gemini | yahoo
    kind: str            # "spot" | "vadeli"
    symbol: str
    backup: bool = False  # yalnız gerçek zamanlı kaynakların hepsi düşerse kullanılır (gecikmeli)

    @property
    def name(self) -> str:
        return f"{VENUE_TR[self.venue]} {self.kind} {self.symbol}"


@dataclass(frozen=True)
class Market:
    key: str                # kısa ad
    label: str              # rapor başlığı
    feeds: tuple[Feed, ...]  # ilk kaynak fiyat seviyesinin referansıdır
    hours: str = "7/24"     # "7/24" | "cme" (CME Globex saatleri dışındaki mumlar atılır)


def _crypto(base: str, cde: str, hl_spot: str) -> tuple[Feed, ...]:
    return (
        Feed("coinbase", "spot", f"{base}-USD"),
        Feed("coinbase", "vadeli", cde),
        Feed("binance", "spot", f"{base}USDT"),
        Feed("binance", "vadeli", f"{base}USDT"),
        Feed("okx", "spot", f"{base}-USDT"),
        Feed("okx", "vadeli", f"{base}-USDT-SWAP"),
        Feed("bybit", "spot", f"{base}USDT"),
        Feed("bybit", "vadeli", f"{base}USDT"),
        Feed("hyperliquid", "vadeli", base),
        Feed("hyperliquid", "spot", hl_spot),
        Feed("gemini", "spot", f"{base.lower()}usd"),
        Feed("gemini", "vadeli", f"{base.lower()}gusdperp"),
    )


MARKETS: dict[str, Market] = {
    "BTC": Market("BTC", "Bitcoin (BTC/USD)", _crypto("BTC", "BIP", "UBTC")),
    "ETH": Market("ETH", "Ethereum (ETH/USD)", _crypto("ETH", "ETP", "UETH")),
    "NASDAQ": Market("NASDAQ", "Nasdaq 100 (US100)", (
        Feed("okx", "vadeli", "US100-USDT-SWAP"),
        Feed("yahoo", "vadeli", "NQ=F", backup=True),
    ), hours="cme"),
    "GOLD": Market("GOLD", "Altın (XAU/USD)", (
        Feed("okx", "vadeli", "XAU-USDT-SWAP"),
        Feed("coinbase", "vadeli", "GOL"),
        Feed("yahoo", "vadeli", "GC=F", backup=True),
    ), hours="cme"),
}

ALIASES = {
    "BTC": "BTC", "BITCOIN": "BTC",
    "ETH": "ETH", "ETHEREUM": "ETH",
    "NASDAQ": "NASDAQ", "NAS": "NASDAQ", "NQ": "NASDAQ", "NAS100": "NASDAQ", "NDX": "NASDAQ", "US100": "NASDAQ",
    "GOLD": "GOLD", "ALTIN": "GOLD", "XAU": "GOLD", "XAUUSD": "GOLD", "GC": "GOLD",
}

# Gün içi seanslar (UTC)
SESSIONS_UTC = {
    "Asya": ((0, 0), (7, 0)),
    "Londra": ((7, 0), (11, 0)),
    "New York": ((12, 30), (17, 0)),
}

# Kurulum planı: 1 stop + 3 hedef. TP1 en az 1,5R.
TP1_MIN_R = 1.5
# Ölçüm (öğrenme / backtest) için kısmi kâr dağılımı: TP1 %50, TP2 %40, TP3 %10; TP1 → stop girişe, TP2 → stop TP1'e
MEASURE_SPLIT = (0.5, 0.4, 0.1)


@dataclass(frozen=True)
class Settings:
    telegram_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str = field(default_factory=lambda: _env("TELEGRAM_CHAT_ID"))
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL"))
    port: int = field(default_factory=lambda: int(_env("PORT", "8080") or 8080))
    # Tarama sıklığı (saniye), 5 dakikalık mum kapanışına hizalanır.
    scan_seconds: int = field(default_factory=lambda: int(_env("SCAN_SECONDS", "300") or 300))
    # Planlı raporlar (UTC, HH:MM virgüllü). TR saati = UTC+3.
    report_times_utc: str = field(default_factory=lambda: _env("REPORT_TIMES_UTC", "06:30,12:00,20:30"))
    # Anlık kurulum bildirimleri: strateji doğrulanana kadar varsayılan KAPALI (kurulumlar yine kaydedilir ve ölçülür).
    alerts_enabled: bool = field(default_factory=lambda: _env("ALERTS_ENABLED", "0") == "1")
    # Gün içi sinyaller: gürültü alanı momentumu (BTC/ETH NY), deneme: Londra kırılımı (BTC) ve fonlama aşırılığı
    noise_alerts: bool = field(default_factory=lambda: _env("NOISE_ALERTS", "1") != "0")
    trial_alerts: bool = field(default_factory=lambda: _env("TRIAL_ALERTS", "1") != "0")
    # Fonlama aşırılığı: doğrulama kriterini geçmedi (n=44), TradingView/Binance verisinde zararda → varsayılan KAPALI
    funding_signals: bool = field(default_factory=lambda: _env("FUNDING_SIGNALS", "0") == "1")
    # Uzun vadeli trend: gün içi tarza uymadığı için bildirim varsayılan kapalı (/trend ile görülür)
    trend_alerts: bool = field(default_factory=lambda: _env("TREND_ALERTS", "0") == "1")
    # İşlem başı tek yön maliyet (komisyon + kayma, oran). Net sonuçlar bununla hesaplanır. 0.0001 = %0,01
    trade_cost: float = field(default_factory=lambda: float(_env("TRADE_COST", "0.0001") or 0.0001))
    min_alert_grade: str = field(default_factory=lambda: _env("MIN_ALERT_GRADE", "A"))
    news_filter: bool = field(default_factory=lambda: _env("NEWS_FILTER", "1") != "0")
    # DRY_RUN=1: Telegram'a hiçbir şey gönderilmez, mesajlar yalnız log'a yazılır (kurulum testi için).
    dry_run: bool = field(default_factory=lambda: _env("DRY_RUN", "0").lower() in ("1", "true", "yes"))


settings = Settings()
