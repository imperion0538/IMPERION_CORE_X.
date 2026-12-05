"""IMPERION QUANTUM — merkezi ayarlar (ortam değişkenleri)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Market:
    key: str      # kısa ad
    label: str    # rapor başlığı
    source: str   # "coinbase" | "yahoo"
    symbol: str   # kaynaktaki sembol


MARKETS: dict[str, Market] = {
    "BTC": Market("BTC", "Bitcoin (BTC/USD)", "coinbase", "BTC-USD"),
    "ETH": Market("ETH", "Ethereum (ETH/USD)", "coinbase", "ETH-USD"),
    "NASDAQ": Market("NASDAQ", "Nasdaq 100 vadeli (NQ)", "yahoo", "NQ=F"),
    "GOLD": Market("GOLD", "Altın vadeli (GC)", "yahoo", "GC=F"),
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
    alerts_enabled: bool = field(default_factory=lambda: _env("ALERTS_ENABLED", "1") != "0")
    min_alert_grade: str = field(default_factory=lambda: _env("MIN_ALERT_GRADE", "A"))
    news_filter: bool = field(default_factory=lambda: _env("NEWS_FILTER", "1") != "0")
    # DRY_RUN=1: Telegram'a hiçbir şey gönderilmez, mesajlar yalnız log'a yazılır (kurulum testi için).
    dry_run: bool = field(default_factory=lambda: _env("DRY_RUN", "0").lower() in ("1", "true", "yes"))


settings = Settings()
