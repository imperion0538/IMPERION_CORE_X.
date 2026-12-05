"""Kuantum-esinli karar motoru.

Gerçek bir kuantum bilgisayar DEĞİLDİR; kuantum hesaplamanın üç fikrini klasik olasılık
hesabıyla uygular:

1. Süperpozisyon  — piyasa tek bir senaryoda değil, 9 senaryo durumunun karışımındadır
   (TREND / DÖNÜŞ / KIRILIM / ŞELALE × LONG/SHORT + YATAY). Her durumun bir genliği vardır.
2. Girişim        — 15m kanıt genliği, 1S ve 4S yön fazlarıyla karmaşık sayı olarak toplanır.
   Üst zamanlar aynı yöndeyse genlikler güçlenir (yapıcı), ters yöndeyse söner (yıkıcı).
3. Ölçüm / çöküş — Born kuralı (|genlik|²) ile olasılık; öğrenilmiş öncül ile güncellenir.
   Bir durum eşiği geçip 15m tetiği de oluşunca "çöker" ve işlem kurulumu üretilir.

Kurulumun beklenen değeri, geçmişte benzer özellik vektörüne sahip anların ("analog evrenler")
gerçek ileri fiyat yollarında aynı işlem planı simüle edilerek ölçülür.
"""
from __future__ import annotations

import cmath
import math
from dataclasses import dataclass, field

import numpy as np

from .features import FeatureSet

STATES = ["TREND_L", "TREND_S", "DONUS_L", "DONUS_S", "KIRILIM_L", "KIRILIM_S", "SELALE_L", "SELALE_S", "YATAY"]
STATE_DIR = {s: (1 if s.endswith("_L") else -1 if s.endswith("_S") else 0) for s in STATES}
STATE_NAME_TR = {
    "TREND_L": "TREND LONG", "TREND_S": "TREND SHORT",
    "DONUS_L": "DÖNÜŞ LONG", "DONUS_S": "DÖNÜŞ SHORT",
    "KIRILIM_L": "KIRILIM LONG", "KIRILIM_S": "KIRILIM SHORT",
    "SELALE_L": "ŞELALE LONG", "SELALE_S": "ŞELALE SHORT",
    "YATAY": "YATAY / BEKLE",
}
# Başlangıç öncülleri — v4.1 backtest bulguları: KIRILIM zayıf, ŞELALE güçlü, long tarafı zayıf.
BASE_PRIOR = {
    "TREND_L": 0.9, "TREND_S": 1.0, "DONUS_L": 0.9, "DONUS_S": 1.0,
    "KIRILIM_L": 0.75, "KIRILIM_S": 0.85, "SELALE_L": 1.0, "SELALE_S": 1.1, "YATAY": 1.0,
}
TF_WEIGHTS = {"15m": 0.5, "1h": 0.3, "4h": 0.2}
VACUUM = 0.22  # "kurulum yok" taban genliği


def _c(x: float) -> float:
    return float(min(1.0, max(0.0, x)))


@dataclass
class Evidence:
    score: float          # 0..1 sürekli kanıt
    trigger: bool         # 15m sert tetik
    stop_ref: float | None = None  # yapısal stop referansı (fiyat)
    note: str = ""


def evidence(fs: FeatureSet, sweep_side: str | None = None) -> dict[str, Evidence]:
    """Bir zaman diliminin son kapanmış mumuna göre 9 durumun kanıtı."""
    cd = fs.cd
    n = len(cd)
    out: dict[str, Evidence] = {}
    if n < 130:
        return {s: Evidence(0.0, False) for s in STATES}
    heat, z, er, cto, phi, rv = fs.heat, fs.z, fs.er, fs.cto, fs.phi, fs.relvol
    a = fs.atr[-1]
    h_now = heat[-1]
    for d in (1, -1):
        sfx = "_L" if d == 1 else "_S"
        hh = heat if d == 1 else 100 - heat          # long perspektifine çevrilmiş ısı
        zz = z * d
        mom = (cto[-1] - phi[-1]) * d
        cto_d = cto[-1] * d

        # --- TREND: soğuma → yeniden ısınma
        min12 = hh[-12:].min()
        s1 = _c((60 - min12) / 25)
        s2 = _c((hh[-1] - 40) / 20)
        s3 = _c(er[-1] / 0.25)
        s4 = 1.0 if zz[-1] <= 2.2 else 0.3
        s5 = _c(mom / 60 + 0.5)
        crossed = any(hh[-k] >= 50 > hh[-k - 1] for k in (1, 2, 3))
        trig = min12 <= 35 and crossed and er[-1] >= 0.18 and zz[-1] <= 2.2
        stop = (cd.l[-12:].min() if d == 1 else cd.h[-12:].max())
        out["TREND" + sfx] = Evidence(math.sqrt(s1 * s2) * (0.5 + 0.5 * s3) * s4 * (0.6 + 0.4 * s5), trig, stop)

        # --- DÖNÜŞ: aşırı ısı + Z uç + likidite süpürmesi / momentum dönüşü
        min6 = hh[-6:].min()
        minz6 = zz[-6:].min()
        swept = (sweep_side == "DİP" and d == 1) or (sweep_side == "TEPE" and d == -1)
        turn = mom > 0
        r1 = _c((20 - min6) / 15)
        r2 = _c((-minz6 - 1) / 1.5)
        rising = hh[-1] > min6 + 5
        trig = min6 <= 12 and minz6 <= -2 and (swept or (turn and rising))
        stop = (cd.l[-6:].min() if d == 1 else cd.h[-6:].max())
        out["DONUS" + sfx] = Evidence(r1 * r2 * (0.6 + 0.4 * swept) * (0.5 + 0.5 * turn), trig, stop)

        # --- KIRILIM: 24 mum aralık kırılımı + ısı sıçraması + hacim
        prior_hi = cd.h[-25:-1].max()
        prior_lo = cd.l[-25:-1].min()
        width = (prior_hi - prior_lo) / a if a > 0 else 99
        brk = (cd.c[-1] - prior_hi) / a if d == 1 else (prior_lo - cd.c[-1]) / a
        jump = (hh[-1] - hh[-5])
        k1 = _c(brk * 2 + 0.5)
        k2 = _c(jump / 30)
        k3 = _c(rv[-1] / 1.3)
        trig = brk > 0 and jump >= 30 and rv[-1] >= 1.3 and width <= 8
        stop = (cd.l[-3:].min() if d == 1 else cd.h[-3:].max())
        out["KIRILIM" + sfx] = Evidence(k1 * k2 * k3 * (1.0 if width <= 8 else 0.4), trig, stop)

        # --- ŞELALE: uçta yapışık ısı + küçük tepki + yeniden ivmelenme
        pinned = (hh[-12:] >= 90).mean()
        pull = hh[-6:].min()
        reacc = (cd.c[-1] > cd.h[-5:-1].max()) if d == 1 else (cd.c[-1] < cd.l[-5:-1].min())
        w1 = _c(pinned / 0.5)
        w2 = _c(er[-1] / 0.25)
        w3 = _c(cto_d / 40)
        trig = pinned >= 0.4 and 60 <= pull < 92 and reacc and er[-1] >= 0.25 and cto_d >= 40
        stop = (cd.l[-4:].min() if d == 1 else cd.h[-4:].max())
        out["SELALE" + sfx] = Evidence(w1 * w2 * w3 * (1.0 if reacc else 0.5), trig, stop)

    out["YATAY"] = Evidence(_c(1 - er[-1] / 0.2) * _c(1 - abs(z[-1]) / 2) * _c(1 - abs(h_now - 50) / 50 + 0.3),
                            False)
    return out


@dataclass
class QuantumState:
    probs: dict[str, float]
    amplitudes: dict[str, complex]
    tf_dirs: dict[str, float]
    vacuum: float
    evidence15: dict[str, Evidence] = field(default_factory=dict)

    @property
    def entropy(self) -> float:
        """Senaryolar arası normalize Shannon entropisi: 0 (tek senaryo baskın) – 1 (tam dağınık).

        "Kurulum yok" (vakum) hariç tutulur; senaryo kütlesi ihmal edilebilirse 1 döner."""
        p = np.array(list(self.probs.values()))
        if p.sum() < 0.05:
            return 1.0
        p = np.clip(p / p.sum(), 1e-12, 1.0)
        return float(-(p * np.log(p)).sum() / np.log(len(p)))

    def ranked(self) -> list[tuple[str, float]]:
        return sorted(self.probs.items(), key=lambda x: -x[1])


def superpose(ev15: dict[str, Evidence], tf_dirs: dict[str, float],
              prior: dict[str, float] | None = None) -> QuantumState:
    """15m kanıtını üst zaman fazlarıyla girişime sok, Born kuralıyla olasılığa çevir."""
    prior = prior or {}
    amps: dict[str, complex] = {}
    for s in STATES:
        d = STATE_DIR[s]
        base = math.sqrt(max(ev15[s].score, 0.0))
        total = complex(TF_WEIGHTS["15m"], 0)
        for tf in ("1h", "4h"):
            D = tf_dirs.get(tf, 0.0)
            m = 0.3 + 0.7 * abs(D)
            if d == 0:
                phase = abs(D) * math.pi / 2          # güçlü trend yatay senaryoyu söndürür
            elif abs(D) < 0.15:
                phase = math.pi / 2                    # nötr: dik bileşen
            else:
                phase = 0.0 if d * D > 0 else math.pi  # aynı yön yapıcı, ters yön yıkıcı
            total += TF_WEIGHTS[tf] * m * cmath.exp(1j * phase)
        amps[s] = base * total
    weights = {s: abs(a) ** 2 * BASE_PRIOR[s] * prior.get(s, 1.0) for s, a in amps.items()}
    z = sum(weights.values()) + VACUUM ** 2
    probs = {s: w / z for s, w in weights.items()}
    return QuantumState(probs=probs, amplitudes=amps, tf_dirs=tf_dirs, vacuum=VACUUM ** 2 / z, evidence15=ev15)


# ---------------------------------------------------------------------------
# Analog evrenler: benzer geçmiş anların gerçek ileri yollarında işlem simülasyonu
# ---------------------------------------------------------------------------

def feature_matrix(fs: FeatureSet) -> np.ndarray:
    cd = fs.cd
    a = np.where(fs.atr > 0, fs.atr, np.nan)
    c = cd.c
    ret4 = np.concatenate((np.zeros(4), c[4:] - c[:-4])) / a
    ret16 = np.concatenate((np.zeros(16), c[16:] - c[:-16])) / a
    X = np.column_stack([
        fs.heat / 100, np.clip(fs.z, -4, 4) / 3, fs.er / 0.5, fs.cto / 100, (fs.cto - fs.phi) / 100,
        np.log(np.clip(fs.relvol, 0.1, 10)), np.clip(ret4, -8, 8) / 4, np.clip(ret16, -16, 16) / 8,
    ])
    return np.nan_to_num(X)


@dataclass
class TradeSim:
    ev_r: float
    p_tp1: float
    p_stop: float
    samples: int
    dist: list[float]


def simulate_trade(path_h: np.ndarray, path_l: np.ndarray, path_c: np.ndarray, entry: float, unit: float,
                   direction: int, r_levels: tuple[float, float, float],
                   split=(0.5, 0.4, 0.1), cost_r: float = 0.0) -> tuple[float, bool, bool, bool]:
    """Tek bir yol üzerinde 1 stop + 3 TP planı. unit = 1R'nin fiyat karşılığı.

    Stop yönetimi: TP1 → stop girişe, TP2 → stop TP1'e. Aynı mumda stop ve TP varsa stop önce (temkinli).
    Dönüş: (R sonucu, TP1 doldu mu, ilk stop mu çalıştı, işlem yol içinde tamamen kapandı mı)
    """
    r1, r2, r3 = r_levels
    stop_r = -1.0
    remaining = 1.0
    result = 0.0
    hits = 0
    first_stop = False
    for hi, lo in zip(path_h, path_l):
        fav = ((hi - entry) if direction == 1 else (entry - lo)) / unit
        adv = ((lo - entry) if direction == 1 else (entry - hi)) / unit
        if adv <= stop_r:
            result += remaining * stop_r
            if hits == 0:
                first_stop = True
            remaining = 0.0
            break
        for k, (lvl, part) in enumerate(zip((r1, r2, r3), split)):
            if hits == k and fav >= lvl:
                result += part * lvl
                remaining -= part
                hits += 1
                stop_r = 0.0 if hits == 1 else r1 if hits == 2 else stop_r
        if remaining <= 1e-9:
            break
    done = remaining <= 1e-9
    if not done and len(path_c):
        last = ((path_c[-1] - entry) if direction == 1 else (entry - path_c[-1])) / unit
        result += remaining * last
    return result - cost_r, hits >= 1, first_stop, done


def analog_universes(fs: FeatureSet, direction: int, stop_atr: float, r_levels: tuple[float, float, float],
                     horizon: int = 48, k: int = 80, cost_r: float = 0.0) -> TradeSim | None:
    X = feature_matrix(fs)
    n = len(X)
    lo_i, hi_i = 130, n - horizon - 1
    if hi_i - lo_i < 200:
        return None
    sd = X[lo_i:hi_i].std(axis=0)
    sd = np.where(sd > 0, sd, 1)
    Xs = X / sd
    q = Xs[-1]
    cand = np.arange(lo_i, hi_i)
    d = np.sqrt(((Xs[cand] - q) ** 2).sum(axis=1))
    order = np.argsort(d)
    picked: list[int] = []
    for idx in order:  # birbirine çok yakın (aynı olay) analogları ayıkla
        t = int(cand[idx])
        if all(abs(t - p) >= 4 for p in picked):
            picked.append(t)
        if len(picked) >= k:
            break
    if len(picked) < 30:
        return None
    dist = np.array([d[np.where(cand == t)[0][0]] for t in picked])
    sigma = np.median(dist) or 1.0
    w = np.exp(-(dist ** 2) / (2 * sigma ** 2))
    cd = fs.cd
    res, tp1, stops = [], [], []
    for t in picked:
        unit = stop_atr * fs.atr[t]
        if unit <= 0:
            continue
        r, h1, st, _ = simulate_trade(cd.h[t + 1:t + 1 + horizon], cd.l[t + 1:t + 1 + horizon],
                                   cd.c[t + 1:t + 1 + horizon], cd.c[t], unit, direction, r_levels, cost_r=cost_r)
        res.append(r)
        tp1.append(h1)
        stops.append(st)
    w = w[:len(res)]
    ws = w.sum()
    res_a = np.array(res)
    # küçük örneklem için 0R'ye doğru Bayesçi büzülme (10 sanal örnek)
    ev = float((res_a * w).sum() / (ws + 10 * w.mean()))
    wm = w.mean()
    p1 = float(((np.array(tp1) * w).sum() + 2 * wm) / (ws + 4 * wm))  # Beta(2,2) öncül
    ps = float((np.array(stops) * w).sum() / ws)
    return TradeSim(ev_r=ev, p_tp1=p1, p_stop=ps, samples=len(res), dist=[float(x) for x in np.percentile(res_a, [10, 50, 90])])
