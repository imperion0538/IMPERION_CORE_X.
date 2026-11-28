# IMPERION Market Data

IMPERION, kripto işlemi öncesinde spot alım-satımı, vadeli pozisyonlanmayı, görünür likiditeyi ve dış piyasa verilerini karşılaştırır. Güncel araştırma panelde, Telegram'da ve 3840 × 2160 PNG kartta açılır. Piyasa verileri için borsa hesabı gerekmez.

| İşlem öncesinde bakılacak soru | Nerede görülür? |
|---|---|
| Borsalar hareketi birlikte mi fiyatlıyor? | `/panel` veya `/api/live?coin=BTC` ile spot/vadeli fiyat medyanı ve borsa farkları |
| Spot ve vadeli tarafta kim baskın? | `/arastirma BTC` ve panelde 15 dk delta, uyumsuzluklar, borsa ve gözlem kapsamı |
| Büyük işlemi fiyat takip etti mi? | `/akis BTC 15m`, panel ve `/api/whale-flow` ile borsa, piyasa ve işlem sonrası tepki |
| Likidite ve işlem maliyeti nasıl? | `/api/intelligence?coin=BTC` ile L2 spread, 10 bin/100 bin/1 milyon USD için iki yönde tahmini kayma |
| Pozisyonlanma veya makro risk var mı? | Güncel OI, 8 saate normalize fonlama, Deribit opsiyonları, haberler, tarihli ETF akışı ve ABD makro takvimi |
| Veri yeterli mi? | `/kalite BTC`, `/api/quality?coin=BTC` ve `/ready` ile kaynak yaşı, kayıt gecikmesi ve yeniden senkronizasyon |

`/api/intelligence` aynı şemada kapanmış 15 dk, 1 saat, 4 saat ve günlük mumları, RSI/ATR/EMA, akışları, fiyat aralıklarını, karşı kanıtları ve eksik kaynakları döndürür. Kısa dönem geçmiş karşılaştırması benzer mum rejimlerinin 4 saat sonraki gözlenen getirilerini ve örnek sayısını verir. Yetersiz geçmişte dağılım gösterilmez. `/api/research-history?coin=BTC` en son araştırma kayıtlarını açar.

- `marketdata/` — ana servis: toplayıcılar, ısı haritası modeli, analiz, Telegram botu, HTTP API.

## Veri kaynakları
WebSocket: Binance (perp + spot işlemler, likidasyonlar, mark/funding), Bybit ve OKX (spot + perp işlemleri ve vadeli likidasyonlar), Bybit ticker (OI ve funding), Coinbase (spot işlemler), Hyperliquid (işlemler, `activeAssetCtx`, `l2Book`).
REST: Binance open interest 30 saniye (public sokette yoktur). Diğer borsaların OI/funding yedeği 5 dakika: Binance, Bybit, OKX, Bitget, Gate, Hyperliquid, Deribit. Deribit opsiyonları 15 dakika.
Canlı L2: Binance spot, Binance USD-M, Bybit spot/perp, Hyperliquid perp. Görünen kayma 10 saniyede bir `book_slip` tablosuna yazılır. Binance sıra zincirinde boşluk görülürse defter yeniden kurulur. Hyperliquid her mesajda tam görünen kitaptır. Dakikalık REST derinlik görüntüleri ayrıdır ve canlı kaymanın yerine geçmez.
Kapanmış her dakika `obs_1m` satırına yazılır: spot ve perp delta, borsa kapanış medyanı, Coinbase–Hyperliquid USD farkı, kaynak sayısı.

Ücretsiz bağlam verileri Farside Investors günlük BTC/ETH ETF akışları, DefiLlama stablecoin arzı, Fair Economy haftalık USD takvimi, CoinDesk RSS ve Bitcoin için mempool.space ağ ölçümlerini içerir. Kaynak kesintisi, eski değer, tamamlanmamış ETF günü ve desteklenmeyen varlık ayrı belirtilir. Zincir üstü adres sahipliği için doğrulanmış etiket sağlayıcısı gerekir.

Funding oranları her borsanın gerçek ödeme aralığına (1/4/8 saat) göre 8 saatliğe normalize edilir.

## Veri bütünlüğü

WebSocket olayları normalleştirilir ve sınırlı kuyruğa alınır. PostgreSQL işlemi, yeni olaylarla dakika özetleri ve eşik aşımı alarmlarını birlikte kaydeder. Borsa kimliği bulunan olaylar yeniden gönderildiğinde bir kez sayılır. Ham kayıtta borsa kimliği bulunmayan olaylar içerikten türetilen anahtarla ayıklanır. Veritabanına yazılmadan önce sürecin kapanması kuyruktaki verileri kaybettirebilir. `/api/replay-check?coin=BTC` kaydedilmiş olaylarla dakika toplamlarını karşılaştırır. Telegram gönderimleri alıcı bazında yeniden denenir. Telegram'ın teslim onayı ile veritabanındaki teslim kaydı arasındaki bir kesinti aynı bildirimin tekrarlanmasına yol açabilir.

Veritabanına yalnızca en son başlayan dağıtım yazabilir (`writer_lock` tablosu ve tetikleyiciler).
Eski bir süreç kapanmadan çalışmaya devam ederse yazmaları reddedilir; yeni kod kilidi kaybettiğinde kendini kapatır.

## Ortam değişkenleri
| Değişken | Açıklama |
|---|---|
| `DATABASE_URL` | PostgreSQL bağlantısı |
| `API_KEY` | `/api/*` uçları için anahtar (`X-API-Key` başlığı) |
| `PUBLIC_READ` | `1` ise `/api/*` okuma uçları anahtarsız açılır, IP başına dakikada 60 istek. DB bağlantı tanılaması daima anahtar ister |
| `TELEGRAM_BOT_TOKEN` | Bot token'ı |
| `TELEGRAM_CHAT_ID` | Komut ve alarm alacak sohbet kimlikleri (virgülle) |
| `COINS` | Varsayılan `BTC,ETH,SOL` |
| `RAW_JOURNAL_TARGET_MIB` | Ham kayıtlar için varsayılan alan hedefi 24 MiB. Eski bölümler yoğunluk arttığında daha erken silinir. |
| `RAW_RETENTION_HOURS` | Ham olayların saklama süresi. Aralık 15 dakika–48 saat, varsayılan 1 saat |
| `WHALE_MIN_USD` | Balina eşiği, varsayılan 250000 (altcoinlerde ×0.4) |
| `ALERT_LIQ_USD`, `ALERT_CASCADE_USD`, `ALERT_WHALE_USD` | Alarm eşikleri |
| `REPORT_HOURS_UTC` | Zamanlı BTC raporu saatleri, örn. `5,13,21` |

## Web paneli

`/panel/research` canlı veri kalitesi, emir defteri, ücretsiz piyasa kaynakları ve Türkçe 4K araştırma kartını ana panelden açar. `/api/forward-evidence` biriken araştırma özetlerinden geçmiş karşılaştırma sunar.
`/panel` üst şeridi yalnız `/api/intelligence` belgesini basar: BAKILIR, BEKLE veya BAKMA. Bu bir skor veya emir değildir. Tahmini likidasyon haritası ayrı karttır ve gerçekleşen likidasyon toplamıyla birleştirilmez. Emir, bakiye ve private API yoktur.

## API

`/api/research4k.png?coin=BTC` yeni araştırma kartını döndürür. `/api/card4k.png` mevcut teknik kartı, `/api/card.png` hızlı özeti sunar. `/api/risk?equity=10000&risk_pct=0.5&entry=60000&stop=59000&fee_bps=5&slippage_bps=5` girilen varsayımlarla pozisyon büyüklüğünü ve maliyeti hesaplar.

`/health`, `/api/analysis?coin=BTC`, `/api/heatmap?coin=BTC&window=1h|4h|24h|7d|30d`, `/api/heatmap.png`, `/api/liquidations`, `/api/whales`, `/api/derivatives`, `/api/options`, `/api/alts`, `/api/cvd`.

Yeni araştırma uçları:
- `/api/research?coin=BTC` — 4 ajanlı orkestrasyon (structure, flow, macro, synthesis) + skorlar
- `/api/macro` — DXY, 10Y, SPX son gözlem
- `/api/scores?coin=BTC` — yön bias + cascade heuristic skorlar

Emir defteri ve grafikler: `/api/depth?coin=BTC` (bantlar, dengesizlik, duvarlar), `/api/orderbook.png?coin=BTC&hours=4`,
`/api/cvd.png?coin=BTC&hours=24`, `/api/liquidations.png?coin=BTC&window=24h`, `/api/card.png?coin=BTC` (canlı analiz kartı), `/api/coins`.

## Telegram komutları
`/btc`, `/eth`, `/sol`, `/analiz COIN` — tam analiz · `/kart [COIN]` — canlı araştırma kartı (3840×2160 PNG), `/kart BTC ozet` — 1920×1080 özet, `/kart arsiv` — 26.11 tarihli 4K kart ·
`/isi [COIN] [1s|4s|24s|7g|30g]` · `/likidasyon` · `/balina` · `/akis` · `/oi` · `/ls` · `/opsiyon` · `/altlar` ·
`/derinlik [COIN]` — emir defteri derinliği ve duvarlar · `/defter [COIN] [1s|4s|24s]` — emir defteri ısı haritası ·
`/cvd [COIN] [4s|24s|7g]` — spot/perp CVD grafiği · `/durum` — akış sağlığı.

Yeni araştırma komutları: `/arastirma [COIN]`, `/senaryo [COIN]`, `/makro`, `/skor [COIN]`.

## Railway

Servis kökü `marketdata` ise başlangıç `python main.py`, sağlık ucu `/health`. Depo kökünden derlenirse `railway.toml` aynı sürece `marketdata` içinden girer. `PORT` ve `DATABASE_URL` Railway tarafından verilir. Emir anahtarı veya private API yoktur.

## Geliştirme
```
cd marketdata
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q            # TEST_DATABASE_URL verilirse veritabanı kilidi testi de çalışır
```
GitHub Actions her push ve PR'da testleri PostgreSQL 16 ile çalıştırır.

Isı haritası tahmini bir modeldir; veriler yatırım tavsiyesi değildir.

### İleri düzey piyasa araştırma katmanı (yeni)

- **Makro veri** (`md/macro.py`): DXY, US 10Y, SPX saatlik poll. `macro_snap` tablosu. Status: observed / insufficient_data.
- **Araştırma orkestratörü** (`md/research.py`): Market Structure, Flow & Liquidity, Macro & Sentiment, Synthesis ajanları mevcut analiz + makro üzerinden çalışır. Yapılandırılmış JSON + Türkçe özet.
- **İşlem öncesi dosya** (`dossier`, `/api/intelligence`): `BAKILIR`, `BEKLE` veya `BAKMA`. `ilgi` en fazla altı bakılacak yerdir. Skor emir değildir ve dosyaya girmez.
- **Likidasyon haritası** (`/api/liquidations/map`): gerçekleşen tasfiye kovaları ile varsayılan kaldıraç modeli yan yana durur. USD tutarları toplanmaz. Panelde Heatmap sayfası bu mesafeyi gösterir.
- **On-chain akış** (`/api/onchain`, `onchain_snap`): BTC için mempool.space, ETH için son bloğun taban ücreti. Cüzdan etiketi ve borsa net akışı yoktur. Diğer coinlerde durum `unsupported` olur.
- **Skorlama** (`md/scoring.py`): Mevcut yön ve cascade hesapları durur. Dosyaya ve panel şeridine girmez. Emir değildir.
- Yeni API: `/api/research`, `/api/macro`, `/api/scores`.
- Telegram: `/arastirma`, `/senaryo`, `/makro`, `/skor`.

On-chain, haber/sentiment ve ML modelleri gelecek entegrasyonlar olarak planlanmıştır. Mevcut sistem gözlenen veriden üretilir; sentetik veri yok.

### Büyük işlem akışı ve fiyat tepkisi

`GET /api/whale-flow?coin=BTC&window=15m&min_price=61000&max_price=62500&limit=20`
borsa ve piyasa türü bazında agresif alış/satış toplamlarını ve en son işlemleri
döndürür. Fiyat sınırları isteğe bağlıdır. Pencereler: `5m`, `15m`, `1h`, `4h`.
Telegram örneği: `/akis BTC 15m 61000 62500`.

Kapsam, her kaynak için veri gözlenen kapalı dakikaların sayısıdır.
Olay listesi mevcut dakikadaki işlemleri de içerir. Fiyat tepkisi,
işlem fiyatından aynı borsa ve piyasanın 1, 5 ve 15 dakika sonraki dakika
kovası kapanışına yüzde değişimdir. Kova henüz kapanmamış veya eksikse
değer `null` kalır. Büyük işlem verisi katılımcı kimliği veya pozisyon açma/kapama
bilgisi içermez.

`/api/analysis` akış pencerelerinde borsa ve piyasa bazında gözlenen dakika
sayısını raporlar. `/health` süreç durumuna ek olarak `data_status` ve
`stale_streams` alanlarını döndürür.

### Telegram 4K kartı ve opsiyon analizi

`/kart arsiv`, 26 Kasım 2026 15:54 TSİ BTC kartını özgün 3840 × 2160
boyutuyla Telegram belgesi olarak gönderir (`/kart` artık canlı kart üretir). Kart, bu sürümde yapılandırılmış
Telegram sohbetlerine bir kez otomatik gönderilir.

`/opsiyon BTC` ve `/api/options?coin=BTC`, Deribit vadeleri için strike
bazında açık pozisyon, USD içsel ödeme eğrisi ve max pain seviyesini gösterir.
Greeks, zincir genelinde mark IV ve forward fiyatından Black-76 ile hesaplanır.
En yüksek OI'lı dört kontrat için Deribit ticker Greeks değerleri ayrıca
`exchange_greeks` alanında bulunur. Greeks model kapsamı OI yüzdesiyle verilir.

GEX, %1 fiyat hareketi başına yaklaşık USD duyarlılığıdır. İmzalı GEX
call pozitif / put negatif varsayımını kullanır. Piyasa yapıcı yönü bilinmez.
Opsiyon alarmları yeni snapshot'ları karşılaştırır. Eşikler:
`OPTIONS_DVOL_CHANGE` (3 puan), `OPTIONS_MAX_PAIN_CHANGE_PCT` (%2),
`OPTIONS_GEX_FLIP_MIN_USD` (1 milyon USD, işaret değişiminin her iki tarafında).

### Piyasa araştırma raporu

`/api/report?coin=BTC&window=15m&min_price=61000&max_price=62500`,
seçilen fiyat bölgesindeki büyük işlemleri spot/perp ayrımı ve işlem sonrası
fiyat tepkileriyle sunar. Rapor, veri kapsamı ile kaynak durumunu da içerir.
Telegram'da `/arastirma BTC` tüm katmanları birleştiren güncel değerlendirmeyi, `/akis BTC 15m` işlem ayrıntılarını sunar.
4K kartın teknik yapısı kapanmış mumlardan hesaplanır. Opsiyon API'si
son kayıt saatini ve 30 dakikayı aşan kayıtlar için eskime durumunu gösterir.

### Advanced research (production integration)

The original Advanced V2 prototype is superseded by the existing Railway single-writer architecture. No synthetic price/OI/funding/flow is injected into production. Redis/NATS/TimescaleDB and the standalone prototype dashboard are not required or deployed; PostgreSQL and the existing web panel remain authoritative.

- `/api/advanced?coin=BTC`: observed per-source closed five-minute flow anomaly z-scores, explicitly heuristic cascade stress estimate (coverage-gated), and Deribit options premium flow.
- `/api/options/flow?coin=BTC`: BTC/ETH inverse options premium flow over the last 15 minutes. Capped responses and invalid records are marked partial; unavailable is not zero. Put/call premium ratio differs from OI ratio.
- `TELEGRAM_CARD_ONLY=1` (default): original 4K design, full-resolution PNG document only. /kart, /btc, /eth, /sol, /analiz and /kart arsiv; other analysis remains available via HTTP API. Scheduled reports and rate-limited alerts send 4K documents. Set 0 only to restore legacy text and summary commands.
- No live order execution or automatic position opening is added. On-chain data and independent durable event streaming remain future integrations, not advertised as live.

### IMPERION CORE X interactive command center

`/panel` is the responsive 4K-capable HTML/CSS dashboard with an animated projected 3D torus/coin, real candle chart, observed CVD, liquidity estimates, orderbook walls, derivatives, Deribit options, whale prints, anomaly and coverage, correlation, health, and original 4K card. No invented trade signals or PnL. `/panel/classic` retains the previous panel. `/api/candles?coin=BTC&frame=15m` accepts monitored coins and 15m/1h/4h. Dashboard polls real APIs every 30s, health every 10s; API key remains in page memory only. 3D geometry is decorative, not an AI model. Fullscreen adapts to the display; the original analysis card is 3840×2160.

### Reference-layout command center
The /panel interface follows the supplied 16:9 reference's four instrument banks and lower analysis panels; responsive stacking on smaller screens. The animated engraved coin and reactor are procedurally drawn, not a flat image of fictional prices. Market sentiment is observed aggressor volume share. Trade feed is limited to recorded whale prints; AI signal/portfolio execution remains unavailable. No fake values are embedded.

## Research dossier v3.0.0

`/panel/intelligence` opens the evidence-linked research workspace; the main panel links to it.
`/api/dossier?coin=BTC` returns the same structured dossier used by Telegram `/dosya BTC`
(UTF-8 document, including when existing card-only mode is enabled). Existing cards and endpoints stay available.

Implemented research calculations:
- Closed-bar heuristic trend/range/volatility expansion/stress/transition classifier, strict gap rejection.
- Two-left/two-right confirmed pivot BOS/CHoCH; three-candle FVG touch/fill lifecycle; UTC-day and last confirmed structure AVWAP (typical-price volume approximation, not tick VWAP); complete previous UTC-session levels.
- Existing coverage-gated spot/perp flow and absorption candidates; sampled 10bps L2 depth changes and consecutive observations. Mid movement, fills and cancellations cannot be separated; no spoofing claim.
- Joint price/OI/funding hypotheses and asynchronous median spot/perp basis with explicit ambiguity.
- Deribit observed mark-IV maturity curve and nearest listed model-25-delta skew with delta/moneyness tolerance and OI coverage. Model Greeks remain separate from exchange Greeks. Populates on the next options poll; BTC/ETH only.
- Timestamp-aligned hourly BTC/ETH relative returns/correlation; monitored sector aggregates when labels are configured.
- Independently time-bounded public context; first-success parallel Ethereum RPC fallback with fresh block validation. A failed feed stays unavailable.
- Evidence IDs, source/method version, observation metadata, coverage references and SHA-256 finding hashes; separate deterministic critic; conditional numeric trigger/invalidation/target, blockers and observed cost estimates.

Dossiers are content-addressed and immutable against UPDATE. Full snapshots are archived once per UTC hour per coin, with unique `(coin,bucket)` and write-once inserts; `/api/dossier/history?coin=BTC` lists the last 48, and `&id=HASH` retrieves the full document. An hourly archive is an observation, not a tick-by-tick audit. Schema creation is additive and idempotent; new tables use the existing single-writer guard. Retention deletion cascades to scenario results.

`/api/dossier/performance?coin=BTC` tracks archived scenarios at 15m/1h/4h/24h after a subsequent closed-15m crossing (modeled entry at that close). Scenarios may enter for 24h, then expire. Same-bar stop/target ambiguity is stop-first; gap stops use the worse open. MFE/MAE are OHLC bar envelopes, not intrabar ordering. Fee/slippage assumptions are frozen per scenario. Binance funding is applied only with bracketing settlement coverage and an entry-notional approximation; otherwise `net_pct` is null. Bybit candle fallback does not borrow Binance funding. Outcomes become terminal after the horizon, and terminal results are not overwritten. Statistics use non-overlapping cohorts, expanding-window resolved-label-only validation, a historical baseline and a 20-sample gate. Early results will be insufficient_samples; no calibrated live win probability or profitability claim.

### Optional configuration (not active without supplied inputs)

| Variable | Meaning |
|---|---|
| `RESEARCH_RETENTION_DAYS` | Full dossier retention, 3–180 days, default 35 |
| `RESEARCH_FEE_BPS`, `RESEARCH_SLIPPAGE_BPS` | Modeled per-side assumptions; default 5 each, not account fees |
| `RESEARCH_SECTORS_JSON` | Mapping, e.g. `{"BTC":"Store of value","ETH":"Smart contracts","SOL":"Smart contracts"}`; aggregates cover monitored members only |
| `RESEARCH_EVENTS_JSON` | Up to 200 sourced operator events: `[{"name":"Protocol upgrade","coin":"ETH","kind":"protocol","at_utc":"2026-12-01T12:00:00Z","source_url":"https://official-source.example/event"}]`. Kinds: unlock/listing/protocol/macro. Example date/URL are documentation only, not installed data. |
| `RESEARCH_ENTITY_OBSERVATIONS_JSON` | Up to 100 operator-supplied labeled-provider observations: coin, provider, source_url (HTTPS), label_method, observed_utc (timezone required), net_exchange_inflow_usd. Over 1h old is stale. This is an input adapter, not a paid-provider account or automatic wallet-label integration. |
| `ETH_RPC_URL` | Optional custom Ethereum JSON-RPC; public output redacts configured URL |
| `OPENAI_API_KEY`, `RESEARCH_LLM_MODEL` | Optional OpenAI language synthesis; absent means deterministic research. Only computed facts are submitted; schema/evidence references are checked, numeric generated prose is rejected, failures fall back. Model wording is unverified and cannot change the decision. No key is exposed in API output. |

Automatic unlock/listing collection and independently verified exchange address labels require a separately selected licensed provider. They are not advertised as running merely because an adapter exists. Model access likewise requires user-provided credentials; no fabricated events, addresses, probabilities or historical outcomes are inserted.

### Archive integrity revision 3.0.1
Full dossiers now store original serialized JSON as TEXT alongside JSONB query fields. Reads verify the SHA-256 against that original payload, preserving negative zero/exponent number representations. Initial v3.0.0 JSONB-only records are retained but excluded from the verified history list; direct lookup labels them `legacy_jsonb_only`. A partial unique index permits one verified hourly replacement without modifying the legacy record.
