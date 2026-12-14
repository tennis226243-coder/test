"""サンプル（合成）データ。API 契約なしで画面と計算を確かめるためのもので、実際の株価ではない。

同じ銘柄・同じ日付なら毎回同じ値になる（乱数の種を銘柄コードと日付から作る）。
日中の値動きは「上昇・下落・もみ合い・上放れ・下放れ・反発・反落」の型から選ぶ。
"""
from __future__ import annotations

import hashlib
import math
from datetime import date, datetime, timedelta
from functools import lru_cache

import numpy as np

from app.data.market import (
    JST, is_trading_day, latest_session_date, previous_trading_day, round_array_to_tick, round_to_tick,
    session_minutes, tick_size, trading_days_back,
)
from app.data.providers.base import Bar, Capabilities, DataStatus, MarketDataProvider, Quote
from app.data.universe import SAMPLE_INDICES, SAMPLE_UNIVERSE, IndexInfo, StockInfo

EPOCH = date(2025, 6, 2)
REGIMES = ["up", "down", "range", "breakout_up", "breakout_down", "reversal_up", "reversal_down"]


def _seed(*parts: object) -> int:
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(h[:8], "big")


@lru_cache(maxsize=64)
def _daily_plan(code: str, base: float, vol: float, end: date) -> dict[date, tuple[float, float, str]]:
    """EPOCH から end までの各営業日の (始値, 終値, 型)。"""
    rng = np.random.default_rng(_seed("daily", code))
    plan: dict[date, tuple[float, float, str]] = {}
    prev = base
    d = EPOCH
    while d <= end:
        if is_trading_day(d):
            pull = -0.03 * math.log(prev / base)
            gap = vol * 0.35 * rng.standard_normal() + pull * 0.3
            o = prev * (1 + gap)
            regime = REGIMES[int(rng.integers(0, len(REGIMES)))]
            mag = abs(rng.standard_normal()) * vol + 0.4 * vol
            sign = {"up": 1, "breakout_up": 1, "reversal_up": 1,
                    "down": -1, "breakout_down": -1, "reversal_down": -1}.get(regime, 0)
            move = sign * mag if sign else vol * 0.25 * rng.standard_normal()
            c = o * (1 + move + pull * 0.7)
            plan[d] = (o, c, regime)
            prev = c
        d += timedelta(days=1)
    return plan


def _plan_for(code: str, base: float, vol: float, d: date) -> tuple[float, float, str]:
    # 年単位でキャッシュを分ける（end を年末にそろえる）
    end = date(d.year, 12, 31) if d.year >= EPOCH.year else EPOCH
    plan = _daily_plan(code, base, vol, end)
    if d in plan:
        return plan[d]
    raise ValueError(f"サンプルデータの範囲外の日付です: {d}")


def _shape(regime: str, t: np.ndarray, tau: float) -> np.ndarray:
    if regime.startswith("breakout"):
        pre = 0.12 * t / tau
        post = 0.12 + 0.88 * np.clip((t - tau) / (1 - tau), 0, 1) ** 0.6
        return np.where(t < tau, pre, post)
    if regime.startswith("reversal"):
        down = -0.9 * np.sin(np.pi / 2 * t / tau)
        up = -0.9 + 1.9 * np.clip((t - tau) / (1 - tau), 0, 1)
        return np.where(t < tau, down, up)
    return t


N_MINUTES = 330


@lru_cache(maxsize=16384)
def _intraday_arrays(code: str, base: float, vol: float, liquidity: float, topix100: bool,
                     is_index: bool, d: date) -> tuple[np.ndarray, ...]:
    """(始値, 高値, 安値, 終値, 出来高) の配列。"""
    o, c, regime = _plan_for(code, base, vol, d)
    n = N_MINUTES
    rng = np.random.default_rng(_seed("intraday", code, d.isoformat()))
    t = np.linspace(0, 1, n + 1)[1:]
    tau = float(rng.uniform(0.25, 0.6))
    path = o + (c - o) * _shape(regime, t, tau)
    sigma = o * vol * (0.9 if regime == "range" else 0.28)
    w = np.cumsum(rng.standard_normal(n)) / math.sqrt(n)
    bridge = (w - t * w[-1]) * sigma
    closes = np.maximum(path + bridge, o * 0.5)
    closes[-1] = c

    minute_sigma = o * vol / math.sqrt(n) * 0.5
    u = np.linspace(-1, 1, n)
    vol_shape = 0.7 + 1.1 * u ** 2
    vols = liquidity / n * vol_shape * rng.lognormal(0, 0.35, n)
    # 値動きが大きい分ほど出来高も増える（トレンドの日は全体に多め）
    steps = np.abs(np.diff(np.concatenate([[o], closes]))) / max(minute_sigma, 1e-9)
    vols *= (0.6 + 0.4 * np.minimum(steps, 4.0)) * (1.25 if regime in ("up", "down") else 1.0)
    if regime.startswith("breakout"):
        k = int(tau * n)
        vols[k:k + 12] *= np.linspace(5, 2, len(vols[k:k + 12]))
    elif regime.startswith("reversal"):
        k = int(tau * n)
        vols[k:k + 10] *= 2.5

    opens = np.concatenate([[o], closes[:-1]])
    highs = np.maximum(opens, closes) + np.abs(rng.standard_normal(n)) * minute_sigma
    lows = np.minimum(opens, closes) - np.abs(rng.standard_normal(n)) * minute_sigma
    if is_index:
        opens, highs, lows, closes = (np.round(x, 2) for x in (opens, highs, lows, closes))
        vols = np.zeros(n)
    else:
        closes = round_array_to_tick(closes, topix100)
        opens = np.concatenate([[round_to_tick(o, topix100)], closes[:-1]])
        highs = np.maximum(round_array_to_tick(highs, topix100, "up"), np.maximum(opens, closes))
        lows = np.minimum(round_array_to_tick(lows, topix100, "down"), np.minimum(opens, closes))
        vols = np.floor(vols / 100) * 100
    return opens, highs, lows, closes, vols


@lru_cache(maxsize=1024)
def _intraday_full(code: str, base: float, vol: float, liquidity: float, topix100: bool,
                   is_index: bool, d: date) -> tuple[Bar, ...]:
    o, h, l, c, v = _intraday_arrays(code, base, vol, liquidity, topix100, is_index, d)
    times = session_minutes(d)
    return tuple(Bar(times[i], float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(v[i]))
                 for i in range(len(times)))


def _daily_bar(arrays: tuple[np.ndarray, ...], d: date) -> Bar:
    o, h, l, c, v = arrays
    return Bar(datetime.combine(d, datetime.min.time(), JST), float(o[0]), float(h.max()),
               float(l.min()), float(c[-1]), float(v.sum()))


def _aggregate_day(bars: tuple[Bar, ...] | list[Bar]) -> Bar:
    return Bar(
        datetime.combine(bars[0].t.date(), datetime.min.time(), JST),
        bars[0].o, max(b.h for b in bars), min(b.l for b in bars), bars[-1].c,
        sum(b.v for b in bars),
    )


def _completed(bars: tuple[Bar, ...], now: datetime) -> list[Bar]:
    """now の時点で確定している足だけを返す。"""
    return [b for b in bars if b.t + timedelta(minutes=1) <= now]


class SampleProvider(MarketDataProvider):
    name = "sample"
    label = "サンプル（合成データ）"
    capabilities = Capabilities(
        m1="native", m5="aggregated", m15="aggregated", daily="native", quote=True, volume=True, vwap=True,
        intraday_today=True, history_intraday=True, latency="sample", min_refresh_interval_sec=30,
        indices=("N225", "TOPIX"),
        notes="画面と計算を確かめるための合成データです。実際の株価ではなく、投資判断には使えません。",
    )

    def __init__(self, stocks: list[StockInfo] | None = None, indices: list[IndexInfo] | None = None):
        self._stocks = stocks or SAMPLE_UNIVERSE
        self._indices = {i.code: i for i in (indices or SAMPLE_INDICES)}

    def universe(self) -> list[StockInfo]:
        return list(self._stocks)

    def _stock_full(self, s: StockInfo, d: date) -> tuple[Bar, ...]:
        return _intraday_full(s.code, s.base_price, s.daily_vol, s.liquidity, s.topix100, False, d)

    def _index_full(self, i: IndexInfo, d: date) -> tuple[Bar, ...]:
        return _intraday_full(i.code, i.base_price, i.daily_vol, 0.0, False, True, d)

    def _require(self, code: str) -> StockInfo:
        s = self.stock(code)
        if s is None:
            raise KeyError(code)
        return s

    def intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        if not is_trading_day(d):
            return []
        return _completed(self._stock_full(self._require(code), d), now)

    def daily(self, code: str, end: date, days: int) -> list[Bar]:
        s = self._require(code)
        return [_daily_bar(_intraday_arrays(s.code, s.base_price, s.daily_vol, s.liquidity, s.topix100,
                                            False, d), d) for d in trading_days_back(end, days)]

    def index_intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        if not is_trading_day(d):
            return []
        return _completed(self._index_full(self._indices[code], d), now)

    def index_daily(self, code: str, end: date, days: int) -> list[Bar]:
        i = self._indices[code]
        return [_daily_bar(_intraday_arrays(i.code, i.base_price, i.daily_vol, 0.0, False, True, d), d)
                for d in trading_days_back(end, days)]

    def quote(self, code: str, now: datetime) -> Quote:
        s = self._require(code)
        d = latest_session_date(now)
        bars = self.intraday(code, d, now)
        prev = _aggregate_day(self._stock_full(s, previous_trading_day(d))).c
        if not bars:  # 寄り付き直後で確定した足がまだない
            return Quote(code, prev, prev, None, None, now)
        price = bars[-1].c
        spread_ticks = 2 if s.market == "グロース" or s.liquidity < 100_000 else 1
        tick = tick_size(price, s.topix100)
        bid = price if spread_ticks == 1 else price - tick
        return Quote(code, price, prev, bid, bid + tick * spread_ticks, bars[-1].t + timedelta(minutes=1))

    def status(self, now: datetime) -> DataStatus:
        d = latest_session_date(now)
        bars = _completed(self._index_full(self._indices["N225"], d), now)
        as_of = bars[-1].t + timedelta(minutes=1) if bars else None
        return DataStatus("sample", as_of, self.name, "サンプルデータです。実際の株価ではありません。")
