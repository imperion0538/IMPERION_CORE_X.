# ⚛️ IMPERION QUANTUM

BTC · ETH · NASDAQ (XYZ100) · GOLD için 7/24 çalışan gün içi karar destek sistemi.
Piyasaları sürekli izler, A+/A long-short kurulumlarını Telegram'a gönderir, E8 kurallarına göre
lot/stop/TP planı çıkarır, her kurulumun sonucunu takip ederek stratejiyi kendi kendine ayarlar.

> **Sistem emir göndermez.** Kurulumu, lotu ve planı önerir; işlemi kullanıcı açar.
> Analizler yatırım tavsiyesi değildir.

## Katmanlar

| # | Katman | Dosya | Görev |
|---|--------|-------|-------|
| 1 | Veri | `quantum/data.py` | Hyperliquid public API (E8 ile aynı fiyat kaynağı), haber takvimi |
| 2 | Özellik | `quantum/features.py` | Isı, regresyon Z, ATR, verimlilik, kompozit trend, göreli hacim |
| 3 | Likidite | `quantum/liquidity.py` | PDH/PDL, Asya aralığı, 1S/4S swing, EQH/EQL, süpürmeler, TP hedefleri |
| 4 | Kuantum motoru | `quantum/qengine.py` | Süperpozisyon → girişim → Born ölçümü; analog evren simülasyonu |
| 5 | Strateji | `quantum/strategy.py` | Kurulum, not (A+/A/B), lot, kâr bütçesi |
| 6 | Risk | `quantum/risk.py` | E8 kuralları, dinamik risk kademesi, devre kesiciler, seans |
| 7 | Öğrenme | `quantum/learning.py` | Sonuç takibi, model × piyasa Bayesçi ağırlıkları, istatistik |
| 8 | Teslim | `quantum/telegram.py`, `report.py` | Telegram bildirim + komutlar (Türkçe) |
| 9 | Orkestrasyon | `quantum/engine.py` | 5 dk tarama, planlı raporlar, komut işleme |
| 10 | Web | `quantum/app.py` | `/health`, `/panel`, `/api/*` |

### "Kuantum" mantığı (dürüst açıklama)
Gerçek kuantum bilgisayar kullanılmaz. Kuantum hesaplamanın fikirleri klasik olasılıkla uygulanır:

- **Süperpozisyon:** Piyasa 9 senaryonun karışımıdır: TREND, DÖNÜŞ, KIRILIM ve ŞELALE'nin her biri long ve short olarak (8 senaryo), artı YATAY.
- **Girişim:** 15m kanıt genliği, 1S/4S yön fazlarıyla karmaşık sayı olarak toplanır. Aynı yön yapıcı, ters yön yıkıcı etki yapar.
- **Ölçüm:** Olasılıklar Born kuralıyla (|genlik|²) hesaplanır, öğrenilmiş öncüllerle çarpılır ve "belirsizlik" durumuna karşı normalize edilir.
- **Analog evrenler:** Bugüne en benzeyen 80 geçmiş anın gerçek ileri yolunda aynı plan (1 stop + 3 TP) simüle edilir. Sonuç beklenen R ve P(TP1) olarak verilir.

### Not kuralı (walk-forward bulgusuna göre)
45 günlük testte (4 piyasa, 399 tetik) yalnız üst zaman uyumu yetmedi (PF 0,66). Hacim Z ve VWAP filtreleri eklenince
sonuç iki yarı dönemde de pozitif oldu (n=44, ort +0,13R, PF 1,25). Örneklem küçük; canlı sonuçlar `/istatistik` ile izlenir.

- **A:** 15m tetiği + 1S ve 4S işlem yönünde + fiyat 15m VWAP'ın (48 mum) doğru tarafında + hacim Z-skoru ≥ 0,6
- **A+:** A + durum olasılığı ≥ %40 + analog EV ≥ +0,20R + P(TP1) ≥ %42 + Londra/NY seansı
- **B:** diğerleri — bildirilmez, öğrenme için kaydedilir

Raporlarda Shannon entropisi "belirsizlik %" olarak gösterilir (bilgi amaçlı).

Kontrol: `python -m quantum.backtest 1500`

## Telegram komutları
`/analiz [btc|eth|nasdaq|gold]` · `/kurulum` · `/plan` · `/hesap` · `/equity 196262` · `/pnl -1200` ·
`/islem +850` · `/acik 2 1000` · `/istatistik` · `/agirlik` · `/kurallar` · `/sessiz` · `/aktif` · `/yardim`

Planlı raporlar varsayılan olarak UTC 06:30 (plan), 12:00 (NY öncesi) ve 20:30'da (gün sonu) gönderilir. Bunlar TR saatiyle 09:30, 15:00 ve 23:30'dur. Ayrıca her pazar laboratuvar raporu gelir.

## Ortam değişkenleri (Railway)
| Değişken | Açıklama |
|---|---|
| `TELEGRAM_BOT_TOKEN` | @BotFather'dan alınan bot anahtarı |
| `TELEGRAM_CHAT_ID` | Bildirimlerin gideceği sohbet. Bot yalnız bu sohbetten komut kabul eder |
| `DATABASE_URL` | Railway Postgres referansı (`${{Postgres.DATABASE_URL}}`) |
| `START_EQUITY` | İlk öz sermaye (varsayılan 200000). Sonra `/equity` ile güncellenir |
| `REPORT_TIMES_UTC` | Planlı rapor saatleri, örn. `06:30,12:00,20:30` |
| `MIN_ALERT_GRADE` | `A` (A+ ve A gönderilir) veya `A+` |
| `SCAN_SECONDS` | Tarama periyodu (varsayılan 300) |
| `NEWS_FILTER` | `1` / `0`: yüksek etkili ABD haberi ±30 dk filtresi |
| `DRY_RUN` | `1`: Telegram'a gönderme, mesajları yalnız log'a yaz (kurulum testi) |

## Geliştirme
```bash
pip install -r requirements-dev.txt
pytest -q
DATABASE_URL=quantum.db uvicorn quantum.app:app --port 8080
```
