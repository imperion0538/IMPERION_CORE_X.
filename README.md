# ⚛️ IMPERION QUANTUM

BTC · ETH · NASDAQ · GOLD için 7/24 çalışan gün içi **karar destek** sistemi.
Dört piyasayı sürekli izler, A+/A long-short day trade kurulumlarını Telegram'a gönderir,
istendiğinde analiz yapar ve her kurulumun gerçek sonucunu takip ederek stratejiyi kendi kendine ayarlar.

> **Sistem işlem açmaz, kapatmaz, hiçbir aracı kuruma / hesaba bağlanmaz.** Yön, giriş, stop ve hedef verir;
> işlem kararı kullanıcınındır. Analizler yatırım tavsiyesi değildir.

## Ne kanıtlandı, ne kanıtlanmadı (araştırma özeti)

| Modül | Durum | Kanıt |
|---|---|---|
| **Uzun vadeli trend** (`quantum/trend.py`) | ✅ Kripto için kanıtlı avantaj | BTC 2017–2026 Sharpe 1,39 (al-tut 0,74), ETH 1,07 (0,65); üç alt dönemin hepsinde üstün. Nasdaq/altında getiri artırmaz, düşüşü ~yarıya indirir (risk filtresi). `research/TREND.md` |
| **Gün içi momentum** — gürültü alanı (`quantum/noise.py`) | 🟡 Kâğıt ileri testte | Zarattini, Aziz, Barbon (2024). BTC/ETH NY seansında brüt kârlı ve tutarlı; net kâr yalnız ≤ %0,02/yön maliyette. `research/LITERATURE.md` |
| A+/A kurulum kuralı (kuantum motoru) | ❌ Kanıtlanmadı | 45 günlük testte veri kaynağına göre işaret değiştirdi; anlık bildirimi varsayılan kapalı |
| Açılış kırılımı, likidite süpürme, VWAP geri çekilme, ilk yarım saat momentumu, BTC 21–23 UTC saat etkisi | ❌ Elendi | 3 yıllık veride, 60/20/20 doğrulama veya yayındaki parametrelerle maliyet sonrası zararda. `research/RESULTS.md`, `research/LITERATURE.md` |

Kâğıt defter (`quantum/paper.py`) gün içi momentumun her canlı kararını sanal olarak kaydeder (gerçek emir yok) ve
sonucu maker (%0,02) ve taker (%0,05) maliyetleriyle ayrı ayrı gösterir: `/gun`.

## Veri kaynakları (çok borsalı uzlaşı, anahtarsız public API)

| Piyasa | Gerçek zamanlı kaynaklar | Yedek |
|---|---|---|
| BTC, ETH | Coinbase spot + vadeli (CDE), Binance spot + vadeli, OKX spot + vadeli, Bybit spot + vadeli, Hyperliquid vadeli + spot, Gemini spot + vadeli | — |
| Nasdaq 100 | OKX `US100-USDT-SWAP` | Yahoo `NQ=F` (~10 dk gecikmeli) |
| Altın | OKX `XAU-USDT-SWAP`, Coinbase altın vadeli (`GOL`) | Yahoo `GC=F` (~10 dk gecikmeli) |

Birleştirme kuralı (`quantum/data.py` → `combine`):
- Fiyat seviyesi listedeki ilk kaynağa göre baz farkı düzeltilir (USDT/USD, vadeli primi).
- Her mumun OHLC'si kaynakların **medyanı**dır. O mumda hacmi 0 olan (bayat) veya medyandan %0,6'dan fazla sapan kaynak atılır.
- 3'ten az kaynak olan mumda fiyat referans kaynaktan alınır; diğerleri yedektir.
- Hacim: her kaynağın kendi tipik hacmine göre normalize edilmiş göreli hacimlerin ortalaması.
- Nasdaq ve Altın'da yalnız CME Globex saatlerindeki mumlar kullanılır (Paz 18:00 – Cum 17:00 New York, günlük 17–18 arası).
- Erişilemeyen kaynak (ör. ülke engeli: Binance vadeli HTTP 451, Bybit HTTP 403) otomatik atlanır; `/kaynak` ve `/health` gösterir.

TradingView notu: CME verisi TradingView'de borsa aboneliği yoksa 10 dk gecikmelidir ve bulut sunucusundan resmi bir API ile çekilemez;
bu yüzden anlık kaynak olarak OKX'in 7/24 işlem gören US100 ve XAU kontratları kullanılır.

## Katmanlar

| # | Katman | Dosya | Görev |
|---|--------|-------|-------|
| 1 | Veri | `quantum/venues.py`, `quantum/data.py` | 6 borsa bağlayıcısı, uzlaşı mumu, CME saat filtresi, haber takvimi |
| 2 | Özellik | `quantum/features.py` | Isı, regresyon Z, ATR, verimlilik, kompozit trend, VWAP, hacim Z |
| 3 | Likidite | `quantum/liquidity.py` | PDH/PDL, Asya aralığı, 1S/4S swing, EQH/EQL, süpürmeler, TP hedefleri |
| 4 | Kuantum motoru | `quantum/qengine.py` | Süperpozisyon → girişim → Born ölçümü; analog evren simülasyonu; entropi |
| 5 | Strateji | `quantum/strategy.py`, `trend.py`, `noise.py`, `paper.py` | Kurulum + not; uzun vadeli trend; gün içi momentum; kâğıt defter |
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
`/analiz [btc|eth|nasdaq|gold]` · `/trend` · `/gun` · `/kurulum` · `/plan` · `/kaynak` · `/istatistik` · `/agirlik` · `/sessiz` · `/aktif` · `/yardim`

Planlı raporlar UTC 06:30 (gün planı), 12:00 (NY öncesi) ve 20:30'da (gün sonu) gelir; TR saatiyle 09:30, 15:00, 23:30.
Her pazar haftalık strateji laboratuvarı raporu gelir.

## Ortam değişkenleri (Railway)
| Değişken | Açıklama |
|---|---|
| `TELEGRAM_BOT_TOKEN` | @BotFather'dan alınan bot anahtarı |
| `TELEGRAM_CHAT_ID` | Bildirimlerin gideceği sohbet. Bot yalnız bu sohbetten komut kabul eder |
| `DATABASE_URL` | Railway Postgres referansı (`${{Postgres.DATABASE_URL}}`) |
| `REPORT_TIMES_UTC` | Planlı rapor saatleri, örn. `06:30,12:00,20:30` |
| `ALERTS_ENABLED` | `0` (varsayılan): anlık kurulum bildirimi gönderilmez, kurulumlar yalnız kaydedilip ölçülür. `1`: gönderilir. Telegram'dan `/aktif` · `/sessiz` ile de değişir |
| `TREND_ALERTS` | `1` (varsayılan): günlük trend sinyali değişince bildirim |
| `NOISE_ALERTS` | `1` (varsayılan): gün içi momentum kâğıt işlemlerini bildir |
| `MIN_ALERT_GRADE` | `A` (A+ ve A gönderilir) veya `A+` |
| `SCAN_SECONDS` | Tarama periyodu (varsayılan 300) |
| `NEWS_FILTER` | `1` / `0`: yüksek etkili ABD haberi ±30 dk filtresi |
| `DRY_RUN` | `1`: Telegram'a gönderme, mesajları yalnız log'a yaz |

## Araştırma
```bash
python -m research.data        # uzun geçmiş veriyi indir (research/.cache)
python -m research.run         # 4 strateji ailesi, 60/20/20 doğrulama
python -m research.literature  # yayınlanmış gün içi stratejiler
python -m research.trend       # uzun vadeli trend takibi
```

## Geliştirme
```bash
pip install -r requirements-dev.txt
pytest -q
DATABASE_URL=quantum.db uvicorn quantum.app:app --port 8080
```
