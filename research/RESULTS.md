# Strateji araştırması — sonuçlar

Tarih: 2026-12-05 07:05 UTC · maliyet dahil (kripto %0,05, altın/Nasdaq %0,02 tek yön)

| Piyasa | Veri | Eğitim → | Doğrulama → | Test → |
|---|---|---|---|---|
| BTC | 15 dk · 105628 mum | 2023-12-01 | 2025-09-21 | 2026-04-29 → 2026-12-05 |
| ETH | 15 dk · 105629 mum | 2023-12-01 | 2025-09-21 | 2026-04-29 → 2026-12-05 |
| GOLD | 15 dk · 39788 mum | 2025-04-09 | 2026-04-07 | 2026-08-06 → 2026-12-04 |
| NASDAQ | 60 dk · 13725 mum | 2024-07-15 | 2025-12-20 | 2026-06-13 → 2026-12-04 |

## A · Açılış aralığı kırılımı
Seçilen ayar (yalnız eğitimden): `{'session': 'NY', 'range_min': 15, 'target': None}`
- Eğitim: n=1506 · %32 · ort -0.007R · Σ -10.3R · PF 0.99 · alt90 -0.110 · maxDD 137.9R
- **Doğrulama: n=492 · %35 · ort +0.030R · Σ +14.8R · PF 1.04 · alt90 -0.126 · maxDD 25.1R**
- Sağlamlık: ızgaradaki 18 ayarın %28'i doğrulamada pozitif
- Doğrulama kriteri: ❌ geçemedi
- Piyasa bazında (doğrulama): BTC n=207 · %34 · ort -0.057R · Σ -11.9R · PF 0.93 · alt90 -0.284 · maxDD 21.4R · ETH n=204 · %37 · ort +0.226R · Σ +46.1R · PF 1.32 · alt90 -0.042 · maxDD 22.3R · GOLD n=81 · %31 · ort -0.240R · Σ -19.5R · PF 0.66 · alt90 -0.492 · maxDD 20.8R · NASDAQ —
- Piyasaya özel en iyi ayar (bilgi amaçlı, aşırı uydurma riski yüksek):
  - BTC `{'session': 'NY', 'range_min': 60, 'target': 2.0}` → doğrulama n=206 · %45 · ort -0.081R · Σ -16.6R · PF 0.82 · alt90 -0.194 · maxDD 27.5R
  - ETH `{'session': 'NY', 'range_min': 15, 'target': None}` → doğrulama n=204 · %37 · ort +0.226R · Σ +46.1R · PF 1.32 · alt90 -0.060 · maxDD 22.3R
  - GOLD `{'session': 'NY', 'range_min': 15, 'target': None}` → doğrulama n=81 · %31 · ort -0.240R · Σ -19.5R · PF 0.66 · alt90 -0.483 · maxDD 20.8R
  - NASDAQ `{'session': 'NY', 'range_min': 60, 'target': None}` → doğrulama n=102 · %55 · ort +0.133R · Σ +13.6R · PF 1.44 · alt90 -0.019 · maxDD 4.6R

## B · Likidite süpürme + dönüş
Seçilen ayar (yalnız eğitimden): `{'levels': 'PD', 'target': 2.0}`
- Eğitim: n=1158 · %38 · ort -0.235R · Σ -272.7R · PF 0.68 · alt90 -0.298 · maxDD 294.2R
- **Doğrulama: n=392 · %32 · ort -0.384R · Σ -150.6R · PF 0.52 · alt90 -0.492 · maxDD 152.9R**
- Sağlamlık: ızgaradaki 9 ayarın %0'i doğrulamada pozitif
- Doğrulama kriteri: ❌ geçemedi
- Piyasa bazında (doğrulama): BTC n=124 · %23 · ort -0.705R · Σ -87.4R · PF 0.29 · alt90 -0.870 · maxDD 87.5R · ETH n=135 · %37 · ort -0.195R · Σ -26.3R · PF 0.72 · alt90 -0.383 · maxDD 29.5R · GOLD n=51 · %31 · ort -0.359R · Σ -18.3R · PF 0.54 · alt90 -0.633 · maxDD 18.3R · NASDAQ n=82 · %38 · ort -0.227R · Σ -18.6R · PF 0.66 · alt90 -0.438 · maxDD 21.6R
- Piyasaya özel en iyi ayar (bilgi amaçlı, aşırı uydurma riski yüksek):
  - BTC `{'levels': 'PD', 'target': 2.0}` → doğrulama n=124 · %23 · ort -0.705R · Σ -87.4R · PF 0.29 · alt90 -0.866 · maxDD 87.5R
  - ETH `{'levels': 'PD', 'target': 3.0}` → doğrulama n=135 · %33 · ort -0.233R · Σ -31.4R · PF 0.68 · alt90 -0.424 · maxDD 38.1R
  - GOLD `{'levels': 'BOTH', 'target': 2.0}` → doğrulama n=114 · %32 · ort -0.364R · Σ -41.5R · PF 0.55 · alt90 -0.570 · maxDD 48.4R
  - NASDAQ `{'levels': 'ASIA', 'target': 3.0}` → doğrulama n=140 · %35 · ort -0.252R · Σ -35.3R · PF 0.62 · alt90 -0.425 · maxDD 35.3R

## C · Trendde VWAP geri çekilmesi
Seçilen ayar (yalnız eğitimden): `{'ema_h': 100, 'target': 2.0}`
- Eğitim: n=1608 · %36 · ort -0.308R · Σ -495.9R · PF 0.63 · alt90 -0.365 · maxDD 497.9R
- **Doğrulama: n=541 · %35 · ort -0.319R · Σ -172.5R · PF 0.62 · alt90 -0.418 · maxDD 174.4R**
- Sağlamlık: ızgaradaki 6 ayarın %0'i doğrulamada pozitif
- Doğrulama kriteri: ❌ geçemedi
- Piyasa bazında (doğrulama): BTC n=183 · %34 · ort -0.476R · Σ -87.1R · PF 0.50 · alt90 -0.645 · maxDD 87.6R · ETH n=202 · %35 · ort -0.314R · Σ -63.5R · PF 0.63 · alt90 -0.481 · maxDD 69.1R · GOLD n=51 · %45 · ort +0.045R · Σ +2.3R · PF 1.06 · alt90 -0.294 · maxDD 9.5R · NASDAQ n=105 · %32 · ort -0.230R · Σ -24.2R · PF 0.67 · alt90 -0.423 · maxDD 26.0R
- Piyasaya özel en iyi ayar (bilgi amaçlı, aşırı uydurma riski yüksek):
  - BTC `{'ema_h': 100, 'target': 1.5}` → doğrulama n=183 · %39 · ort -0.497R · Σ -90.9R · PF 0.44 · alt90 -0.647 · maxDD 90.9R
  - ETH `{'ema_h': 50, 'target': 2.0}` → doğrulama n=199 · %34 · ort -0.323R · Σ -64.2R · PF 0.63 · alt90 -0.490 · maxDD 68.0R
  - GOLD `{'ema_h': 50, 'target': 2.0}` → doğrulama n=52 · %44 · ort -0.033R · Σ -1.7R · PF 0.96 · alt90 -0.380 · maxDD 12.2R
  - NASDAQ `{'ema_h': 50, 'target': 2.0}` → doğrulama n=111 · %37 · ort -0.124R · Σ -13.7R · PF 0.81 · alt90 -0.320 · maxDD 19.9R

## D · Fonlama aşırılığı (ters yön)
Seçilen ayar (yalnız eğitimden): `{'q': 0.95, 'session': 'NY', 'target': 2.0}`
- Eğitim: n=147 · %41 · ort -0.008R · Σ -1.2R · PF 0.99 · alt90 -0.192 · maxDD 21.7R
- **Doğrulama: n=44 · %50 · ort +0.367R · Σ +16.1R · PF 1.70 · alt90 -0.013 · maxDD 6.3R**
- Sağlamlık: ızgaradaki 8 ayarın %75'i doğrulamada pozitif
- Doğrulama kriteri: ❌ geçemedi
- Piyasa bazında (doğrulama): BTC n=27 · %56 · ort +0.500R · Σ +13.5R · PF 2.09 · alt90 +0.053 · maxDD 6.3R · ETH n=17 · %41 · ort +0.155R · Σ +2.6R · PF 1.24 · alt90 -0.382 · maxDD 5.3R
- Piyasaya özel en iyi ayar (bilgi amaçlı, aşırı uydurma riski yüksek):
  - BTC `{'q': 0.95, 'session': 'LON', 'target': 2.0}` → doğrulama n=21 · %38 · ort -0.130R · Σ -2.7R · PF 0.81 · alt90 -0.598 · maxDD 8.3R
  - ETH `{'q': 0.9, 'session': 'LON', 'target': 2.0}` → doğrulama n=26 · %42 · ort +0.123R · Σ +3.2R · PF 1.23 · alt90 -0.314 · maxDD 4.6R

## Özet
| Aile | Doğrulama | Kriter |
|---|---|---|
| A · Açılış aralığı kırılımı | n=492 · %35 · ort +0.030R · Σ +14.8R · PF 1.04 · alt90 -0.126 · maxDD 25.1R | ❌ |
| B · Likidite süpürme + dönüş | n=392 · %32 · ort -0.384R · Σ -150.6R · PF 0.52 · alt90 -0.492 · maxDD 152.9R | ❌ |
| C · Trendde VWAP geri çekilmesi | n=541 · %35 · ort -0.319R · Σ -172.5R · PF 0.62 · alt90 -0.418 · maxDD 174.4R | ❌ |
| D · Fonlama aşırılığı (ters yön) | n=44 · %50 · ort +0.367R · Σ +16.1R · PF 1.70 · alt90 -0.013 · maxDD 6.3R | ❌ |

_Süre: 30 s_
