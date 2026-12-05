"""IMPERION QUANTUM — merkezi ayarlar (ortam değişkenleri)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Market:
    key: str          # kullanıcıya görünen kısa ad
    coin: str         # Hyperliquid coin adı
    label: str        # rapor başlığı
    e8_symbol: str    # E8 tarafındaki sembol (bilgi amaçlı)


MARKETS: dict[str, Market] = {
    "BTC": Market("BTC", "BTC", "Bitcoin", "HL_PERP_BTC"),
    "ETH": Market("ETH", "ETH", "Ethereum", "HL_PERP_ETH"),
    "NASDAQ": Market("NASDAQ", "xyz:XYZ100", "Nasdaq 100 (XYZ100)", "XYZ100"),
    "GOLD": Market("GOLD", "xyz:GOLD", "Altın (GOLD)", "GOLD"),
}

ALIASES = {
    "BTC": "BTC", "BITCOIN": "BTC",
    "ETH": "ETH", "ETHEREUM": "ETH",
    "NASDAQ": "NASDAQ", "NAS": "NASDAQ", "NQ": "NASDAQ", "XYZ100": "NASDAQ", "NDX": "NASDAQ",
    "GOLD": "GOLD", "ALTIN": "GOLD", "XAU": "GOLD", "XAUUSD": "GOLD",
}


@dataclass(frozen=True)
class Settings:
    telegram_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str = field(default_factory=lambda: _env("TELEGRAM_CHAT_ID"))
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL"))
    port: int = field(default_factory=lambda: int(_env("PORT", "8080") or 8080))
    # Tarama sıklığı (saniye). 15m mum kapanışına hizalanır.
    scan_seconds: int = field(default_factory=lambda: int(_env("SCAN_SECONDS", "300") or 300))
    # Planlı raporlar (UTC, HH:MM virgüllü). TR saati = UTC+3.
    report_times_utc: str = field(default_factory=lambda: _env("REPORT_TIMES_UTC", "06:30,12:00,20:30"))
    # E8 hesabı başlangıç değerleri — /equity ve /pnl ile Telegram'dan güncellenir.
    start_equity: float = field(default_factory=lambda: _float("START_EQUITY", 200000.0))
    initial_balance: float = field(default_factory=lambda: _float("INITIAL_BALANCE", 200000.0))
    alerts_enabled: bool = field(default_factory=lambda: _env("ALERTS_ENABLED", "1") != "0")
    min_alert_grade: str = field(default_factory=lambda: _env("MIN_ALERT_GRADE", "A"))
    news_filter: bool = field(default_factory=lambda: _env("NEWS_FILTER", "1") != "0")
    # DRY_RUN=1: Telegram'a hiçbir şey gönderilmez, mesajlar yalnız log'a yazılır (kurulum testi için).
    dry_run: bool = field(default_factory=lambda: _env("DRY_RUN", "0").lower() in ("1", "true", "yes"))


# --- E8 kuralları (onaylanan kural seti) ---
E8 = {
    "floor": 180000.0,           # statik kayıp tabanı
    "daily_loss_pct": 2.5,       # günlük limit, gün başı bakiyesine göre
    "daily_profit_cap": 4000.0,  # E8 günlük kâr tavanı
    "target": 220000.0,
    # kişisel devre kesiciler
    "daily_no_new_trade": -1500.0,
    "daily_force_close": -2500.0,
    "daily_profit_close": 3000.0,
    "weekly_stop": -4000.0,
    "max_trades_per_day": 3,
    "max_open_positions": 2,
    "max_leverage": 5.0,
    "tp_split": (0.5, 0.4, 0.1),
    "tp1_min_r": 1.5,
}

# Öz sermayeye göre dinamik risk kademeleri: (alt sınır, işlem riski $, toplam açık risk $, sadece A+)
RISK_TIERS = [
    (200000.0, 750.0, 1500.0, False),
    (195000.0, 500.0, 1000.0, False),
    (190000.0, 300.0, 600.0, False),
    (185000.0, 200.0, 400.0, True),
]

SESSIONS_UTC = {
    "Asya": ((0, 0), (7, 0)),
    "Londra": ((7, 0), (11, 0)),
    "New York": ((12, 30), (17, 0)),
}

settings = Settings()
