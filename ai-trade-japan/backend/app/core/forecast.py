"""株価の予想レンジ（統計的な目安）。

一点の株価を当てるものではなく、直近の5分足の値動きの大きさ（ボラティリティ）から
「この先 k 本（5分ごと）の終値が、およそこの範囲に入りやすい」という幅を示す。

- 中心線：現在値に、直近の値動きの向きを弱めて（減衰させて）足したもの。向きは最大でも 0.5σ/本に抑える。
- 幅：5分ごとの対数収益率の標準偏差 σ を使い、k 本先は ±z·σ·√k。z は正規分布の値（68%：1、95%：1.96）を下限に、
  過去の予想の実際の外れ方から決める（値動きは正規分布より裾が厚いことが多いため）。
- 使うのは確定した5分足だけ。欠けのある足・昼休みや前日をまたぐ値動き（ギャップ）は σ の計算に使わない。
- 予想する時刻は取引時間内だけ（昼休みを飛ばし、大引けを越えない）。
- 同じ方法で過去のデータを検証し、実際に幅に入った割合（的中率）を一緒に返す。

これは確率的な目安であり、将来の株価を保証しない。急なニュース・板の薄さ・寄り付きの値動きなどは反映できない。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

import numpy as np

from app.data.market import JST
from app.data.providers.base import Bar

STEP_MIN = 5
MIN_RETURNS = 20  # σ の計算に必要な収益率の最小数
LOOKBACK = 120  # σ の計算に使う直近の収益率の数
DRIFT_WINDOW = 12
DRIFT_DECAY = 0.8
Z68, Z95 = 1.0, 1.96
SESSIONS = ((time(9, 0), time(11, 30)), (time(12, 30), time(15, 30)))


@dataclass
class ForecastPoint:
    t: datetime
    center: float
    lo68: float
    hi68: float
    lo95: float
    hi95: float

    def to_dict(self) -> dict:
        return {"time": self.t.isoformat(), "center": round(self.center, 2), "lo68": round(self.lo68, 2),
                "hi68": round(self.hi68, 2), "lo95": round(self.lo95, 2), "hi95": round(self.hi95, 2)}


@dataclass
class Calibration:
    """過去のデータで同じ方法を試した結果（horizon 本先）。"""
    samples: int = 0
    within68: int = 0
    within95: int = 0
    direction_samples: int = 0
    direction_hit: int = 0

    def to_dict(self) -> dict:
        def r(a: int, b: int) -> float | None:
            return round(a / b * 100, 1) if b else None
        return {"samples": self.samples, "within68_pct": r(self.within68, self.samples),
                "within95_pct": r(self.within95, self.samples), "direction_samples": self.direction_samples,
                "direction_hit_pct": r(self.direction_hit, self.direction_samples)}


@dataclass
class Forecast:
    base_time: datetime  # 予想の起点（最後の確定5分足の終わり）
    base_price: float
    sigma: float  # 5分ごとの対数収益率の標準偏差
    drift: float  # 1本あたりの向き（対数）
    points: list[ForecastPoint]
    calibration: Calibration
    returns_used: int
    notes: list[str] = field(default_factory=list)
    z68: float = Z68  # 幅の倍率（過去の外れ方で補正したもの）
    z95: float = Z95

    def to_dict(self) -> dict:
        return {"base_time": self.base_time.isoformat(), "base_price": self.base_price,
                "sigma_pct": round(self.sigma * 100, 3), "drift_pct": round(self.drift * 100, 3),
                "points": [p.to_dict() for p in self.points], "calibration": self.calibration.to_dict(),
                "returns_used": self.returns_used, "notes": self.notes, "z68": self.z68, "z95": self.z95}


def _segment(t: datetime) -> tuple:
    """足が属する場（日付・前場/後場）。この境目をまたぐ値動きは σ に使わない。"""
    lt = t.astimezone(JST)
    return (lt.date(), 0 if lt.time() < SESSIONS[1][0] else 1)


def clean_returns(bars: list[Bar]) -> list[float]:
    """同じ場の中で連続した（間が5分ちょうどの）欠けのない5分足どうしの対数収益率。"""
    out = []
    for a, b in zip(bars, bars[1:]):
        if getattr(a, "missing", 0) or getattr(b, "missing", 0):
            continue
        if _segment(a.t) != _segment(b.t) or b.t - a.t != timedelta(minutes=STEP_MIN):
            continue
        if a.c > 0 and b.c > 0:
            out.append(math.log(b.c / a.c))
    return out


def future_times(last_start: datetime, steps: int) -> list[datetime]:
    """最後の5分足の次から steps 本分の足の開始時刻（昼休みを飛ばし、大引けを越えない）。"""
    out: list[datetime] = []
    t = last_start
    while len(out) < steps:
        t = t + timedelta(minutes=STEP_MIN)
        lt = t.astimezone(JST).time()
        if SESSIONS[0][1] <= lt < SESSIONS[1][0]:  # 昼休み
            t = datetime.combine(t.astimezone(JST).date(), SESSIONS[1][0], JST)
            lt = SESSIONS[1][0]
        if lt >= time(15, 25):  # 15:25 からは大引けの板寄せで、5分足の予想はしない
            break
        out.append(t)
    return out


def _params(returns: list[float]) -> tuple[float, float]:
    r = np.array(returns[-LOOKBACK:])
    sigma = float(r.std(ddof=1))
    mu = float(np.mean(returns[-DRIFT_WINDOW:])) * 0.5
    mu = max(-0.5 * sigma, min(0.5 * sigma, mu))
    return sigma, mu


MIN_ERRORS = 30  # 幅の補正に必要な過去の検証数


def _band(price: float, sigma: float, mu: float, k: int, z68: float = Z68,
          z95: float = Z95) -> tuple[float, float, float, float, float]:
    drift = mu * sum(DRIFT_DECAY ** i for i in range(1, k + 1))
    s = sigma * math.sqrt(k)
    c = math.log(price) + drift
    return (math.exp(c), math.exp(c - z68 * s), math.exp(c + z68 * s), math.exp(c - z95 * s), math.exp(c + z95 * s))


def _widths(errors: list[float]) -> tuple[float, float]:
    """過去の予想の外れ方（σ√k で割った誤差の絶対値）から、68%・95% の幅の倍率を決める。

    実際の値動きは正規分布より裾が厚いことが多いので、過去に実際に 68%・95% が入った幅を使う。
    狭くはしない（正規分布の幅を下限にする）。検証数が少ないうちは正規分布の幅のまま。
    """
    if len(errors) < MIN_ERRORS:
        return Z68, Z95
    e = np.abs(np.array(errors))
    z68 = max(Z68, float(np.quantile(e, 0.68)))
    z95 = max(Z95, float(np.quantile(e, 0.95)), z68)
    return z68, z95


def calibrate(bars: list[Bar], horizon: int) -> tuple[Calibration, list[float]]:
    """過去の各時点で、その時点までに分かっていたデータだけで幅を作り、horizon 本先の実際の終値が
    入ったかを数える（先読みしない）。幅の補正も、その時点までに答えが出ていた検証だけから決める。"""
    cal = Calibration()
    done: list[tuple[datetime, float]] = []  # (答えが出た時刻, 標準化した誤差)
    for i in range(len(bars) - horizon):
        target = bars[i + horizon]
        if _segment(bars[i].t) != _segment(target.t) or target.t - bars[i].t != timedelta(minutes=STEP_MIN * horizon):
            continue  # 昼休み・日をまたぐもの、途中に欠けがあるものは数えない
        past = clean_returns(bars[: i + 1])
        if len(past) < MIN_RETURNS:
            continue
        sigma, mu = _params(past)
        if sigma <= 0:
            continue
        known = [e for t, e in done if t <= bars[i].t]
        z68, z95 = _widths(known)
        c, lo68, hi68, lo95, hi95 = _band(bars[i].c, sigma, mu, horizon, z68, z95)
        cal.samples += 1
        cal.within68 += lo68 <= target.c <= hi68
        cal.within95 += lo95 <= target.c <= hi95
        if abs(c - bars[i].c) > 1e-9 and target.c != bars[i].c:
            cal.direction_samples += 1
            cal.direction_hit += (c > bars[i].c) == (target.c > bars[i].c)
        done.append((target.t, (math.log(target.c) - math.log(c)) / (sigma * math.sqrt(horizon))))
    return cal, [e for _, e in done]


def forecast(bars_5m: list[Bar], steps: int = 6) -> Forecast | None:
    """確定した5分足（古い順・前日分を含む）から予想レンジを作る。データが足りなければ None。"""
    bars = [b for b in bars_5m if getattr(b, "confirmed", True)]
    if not bars:
        return None
    returns = clean_returns(bars)
    if len(returns) < MIN_RETURNS:
        return None
    sigma, mu = _params(returns)
    if not sigma > 0:
        return None
    last = bars[-1]
    cal, errors = calibrate(bars, steps)
    z68, z95 = _widths(errors)
    times = future_times(last.t, steps)
    points = []
    for k, t in enumerate(times, start=1):
        c, lo68, hi68, lo95, hi95 = _band(last.c, sigma, mu, k, z68, z95)
        points.append(ForecastPoint(t, c, lo68, hi68, lo95, hi95))
    notes = []
    if len(times) < steps:
        notes.append("大引けが近いため、予想は取引時間内（15:25 の足の前）までです")
    if len(errors) < MIN_ERRORS:
        notes.append("過去の検証がまだ少ないため、幅は正規分布の仮定のままです（実際より狭い可能性があります）")
    return Forecast(last.t + timedelta(minutes=STEP_MIN), last.c, sigma, mu, points, cal,
                    min(len(returns), LOOKBACK), notes, round(z68, 2), round(z95, 2))
