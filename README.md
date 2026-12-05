# ⚛️ IMPERION QUANTUM

BTC · ETH · NASDAQ · GOLD için 7/24 çalışan gün içi **karar destek** sistemi.
Dört piyasayı sürekli izler, A+/A long-short day trade kurulumlarını Telegram'a gönderir,
istendiğinde analiz yapar ve her kurulumun gerçek sonucunu takip ederek stratejiyi kendi kendine ayarlar.

> **Sistem işlem açmaz, kapatmaz, hiçbir aracı kuruma / hesaba bağlanmaz.** Yön, giriş, stop ve hedef verir;
> işlem kararı kullanıcınındır. Analizler yatırım tavsiyesi değildir.

## Veri kaynakları (genel piyasa, ücretsiz, anahtarsız)

| Piyasa | Kaynak | Sembol |
|---|---|---|
| Bitcoin | Coinbase Exchange public API | `BTC-USD` |
| Ethereum | Coinbase Exchange public API | `ETH-USD` |
| Nasdaq 100 | Yahoo Finance (vadeli) | `NQ=F` |
| Altın | Yahoo Finance (vadeli) | `GC=F` |

4 saatlik mumlar 1 saatlikten üretilir. Vadeli piyasalar kapalıyken (hafta sonu, seans arası) kurulum üretilmez,
analiz "piyasa kapalı" notuyla gösterilir.

## Katmanlar

| # | Katman | Dosya | Görev |
|---|--------|-------|-------|
| 1 | Veri | `quantum/data.py` | Coinbase + Yahoo mumları, ForexFactory haber takvimi |
| 2 | Özellik | `quantum/features.py` | Isı, regresyon Z, ATR, verimlilik, kompozit trend, VWAP, hacim Z |
| 3 | Likidite | `quantum/liquidity.py` | PDH/PDL, Asya aralığı, 1S/4S swing, EQH/EQL, süpürmeler, TP hedefleri |
| 4 | Kuantum motoru | `quantum/qengine.py` | Süperpozisyon → girişim → Born ölçümü; analog evren simülasyonu; entropi |
| 5 | Strateji | `quantum/strategy.py` | Kurulum (giriş/stop/3 TP) ve not (A+/A/B) |
| 6 | Seans | `quantum/sessions.py` | Asya / Londra / New York |
| 7 | Öğrenme | `quantum/learning.py` | Sonuç takibi, model × piyasa Bayesçi ağırlıkları, istatistik |
| 8 | Teslim | `quantum/telegram.py`, `report.py` | Telegram bildirim + komutlar (Türkçe) |
| 9 | Orkestrasyon | `quantum/engine.py` | 5 dk tarama, planlı raporlar, komut işleme |
| 10 | Web | `quantum/app.py` | `/health`, `/panel`, `/api/*` |

### "Kuantum" mantığı (dürüst açıklama)
Gerçek kuantum bilgisayar kullanılmaz; kuantum hesaplamanın fikirleri klasik olasılıkla uygulanır:

- **Süperpozisyon:** Piyasa 9 senaryonun karışımıdır: TREND, DÖNÜŞ, KIRILIM, ŞELALE (her biri long/short) ve YATAY.
- **Girişim:** 15m kanıt genliği, 1S/4S yön fazlarıyla karmaşık sayı olarak toplanır. Aynı yön yapıcı, ters yön yıkıcı etki yapar.
- **Ölçüm:** Olasılıklar Born kuralıyla (|genlik|²) hesaplanır, öğrenilmiş öncüllerle çarpılır, "kurulum yok" durumuna karşı normalize edilir.
- **Analog evrenler:** Bugüne en benzeyen 80 geçmiş anın gerçek ileri yolunda aynı plan (1 stop + 3 TP) simüle edilir → beklenen R ve P(TP1).
- **Entropi:** Senaryolar ne kadar dağınıksa belirsizlik o kadar yüksek gösterilir.

### Not kuralı
- **A:** 15m tetiği + 1S ve 4S işlem yönünde + fiyat 15m VWAP'ın (48 mum) doğru tarafında + hacim Z-skoru ≥ 0,6
- **A+:** A + senaryo olasılığı ≥ %40 + analog EV ≥ +0,20R + P(TP1) ≥ %42 + Londra/NY seansı
- **B:** diğerleri — bildirilmez, yalnız öğrenme için kaydedilir
- Yüksek etkili ABD haberi ±30 dk içinde her kurulum B'ye düşer.

Ölçüm planı: TP1'de %50, TP2'de %40, TP3'te %10; TP1 sonrası stop girişe, TP2 sonrası TP1'e.
Geçmiş test: `python -m quantum.backtest 4300` (≈45 gün 15m).

## Telegram komutları
`/analiz [btc|eth|nasdaq|gold]` · `/kurulum` · `/plan` · `/istatistik` · `/agirlik` · `/sessiz` · `/aktif` · `/yardim`

Planlı raporlar UTC 06:30 (gün planı), 12:00 (NY öncesi) ve 20:30'da (gün sonu) gelir; TR saatiyle 09:30, 15:00, 23:30.
Her pazar haftalık strateji laboratuvarı raporu gelir.

## Ortam değişkenleri (Railway)
| Değişken | Açıklama |
|---|---|
| `TELEGRAM_BOT_TOKEN` | @BotFather'dan alınan bot anahtarı |
| `TELEGRAM_CHAT_ID` | Bildirimlerin gideceği sohbet. Bot yalnız bu sohbetten komut kabul eder |
| `DATABASE_URL` | Railway Postgres referansı (`${{Postgres.DATABASE_URL}}`) |
| `REPORT_TIMES_UTC` | Planlı rapor saatleri, örn. `06:30,12:00,20:30` |
| `MIN_ALERT_GRADE` | `A` (A+ ve A gönderilir) veya `A+` |
| `SCAN_SECONDS` | Tarama periyodu (varsayılan 300) |
| `NEWS_FILTER` | `1` / `0`: yüksek etkili ABD haberi ±30 dk filtresi |
| `DRY_RUN` | `1`: Telegram'a gönderme, mesajları yalnız log'a yaz |

## Geliştirme
```bash
pip install -r requirements-dev.txt
pytest -q
DATABASE_URL=quantum.db uvicorn quantum.app:app --port 8080
```
