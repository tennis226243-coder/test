"""銘柄ごとの判定材料（特徴量）を、指定時刻までに確定したデータだけから計算する。"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime

import numpy as np

from app.core import indicators as ind
from app.core.timeframes import resample
from app.data.market import previous_trading_day, tick_size
from app.data.providers.base import Bar, MarketDataProvider
from app.data.universe import StockInfo

MIN_1M_BARS = 15  # これより少ないと判定しない（寄り直後など）


@dataclass
class Features:
    code: str
    name: str
    market: str
    shortable: bool
    topix100: bool
    as_of: datetime
    price: float
    prev_close: float
    change: float
    change_pct: float
    volume: float
    turnover: float
    tick: float
    spread_ticks: float | None
    # 15分足（トレンド）
    m15_sma5: float | None
    m15_sma25: float | None
    m15_sma75: float | None
    m15_sma25_slope: float | None  # 5本前比 %
    # 5分足（エントリー）
    m5_close: float
    m5_rsi: float | None
    m5_rsi_prev: float | None
    m5_macd_hist: float | None
    m5_macd_hist_prev: float | None
    m5_atr: float | None
    m5_vol_ratio: float | None  # 直近5分足出来高 / 過去20本平均
    m5_bb_upper: float | None
    m5_bb_lower: float | None
    m5_recent_high: float | None  # 直近12本（現在の足を除く）の高値
    m5_recent_low: float | None
    vwap: float | None
    vwap_cross_up: bool  # 直近3本で VWAP を上抜け
    vwap_cross_down: bool
    day_high_before: float | None  # 現在の5分足より前の当日高値
    day_low_before: float | None
    # 1分足
    m1_momentum: float | None  # 5本前比 %
    change_5min_pct: float | None
    # 日足
    d_sma25: float | None
    d_sma75: float | None
    prev_high: float | None
    prev_low: float | None
    avg_turnover_20d: float | None
    # データの欠け：直近の確定5分足で約定（1分足）がなかった分の数。0 でなければ判定に使わない
    m5_missing: int = 0

    def to_dict(self) -> dict:
        d = asdict(self)
        d["as_of"] = self.as_of.isoformat()
        return d


def _f(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return None if np.isnan(x) else x


@dataclass
class PriorCache:
    """前の営業日分の足（バックテストで毎回作り直さないため）。"""
    m15: list[Bar]
    m5: list[Bar]


def make_prior_cache(prior_1m: list[Bar]) -> PriorCache:
    return PriorCache(resample(prior_1m, 15), resample(prior_1m, 5, drop_incomplete=True))


def compute_features(info: StockInfo, today_1m: list[Bar], prior_1m: list[Bar], daily: list[Bar],
                     bid: float | None, ask: float | None, cache: PriorCache | None = None) -> Features | None:
    """today_1m: 当日の確定1分足、prior_1m: 前の数営業日の1分足（古い順）、daily: 前日までの日足。"""
    if len(today_1m) < MIN_1M_BARS or len(daily) < 2:
        return None
    price = today_1m[-1].c
    prev_close = daily[-1].c
    a1 = ind.arrays(today_1m)

    cache = cache or make_prior_cache(prior_1m)
    m5_today = resample(today_1m, 5, drop_incomplete=True)
    m15 = cache.m15 + resample(today_1m, 15)
    m5_all = cache.m5 + m5_today
    if len(m5_today) < 2:
        return None
    c15 = np.array([b.c for b in m15])
    a5 = ind.arrays(m5_all)

    s5, s25, s75 = ind.sma(c15, 5), ind.sma(c15, 25), ind.sma(c15, 75)
    slope = None
    if len(s25) > 6 and not np.isnan(s25[-6]):
        slope = (s25[-1] / s25[-6] - 1) * 100

    rsi = ind.rsi(a5["c"])
    _, _, hist = ind.macd(a5["c"])
    atr = ind.atr(a5["h"], a5["l"], a5["c"])
    bbu, bbl = ind.bollinger_last(a5["c"])
    # 出来高倍率：直近の確定5分足の出来高 ÷ 過去の営業日の同じ時間帯の平均（時間帯の偏りを除く）
    vol_ratio = None
    last5 = m5_today[-1]
    same_slot = [b.v for b in cache.m5 if b.t.time() == last5.t.time()]
    if same_slot and sum(same_slot) > 0:
        vol_ratio = float(last5.v / (sum(same_slot) / len(same_slot)))

    hist5 = m5_all[-13:-1]
    vw = ind.vwap(a1["h"], a1["l"], a1["c"], a1["v"])
    # 5分足の区切りごとの VWAP で上抜け/下抜けを判定
    cross_up = cross_down = False
    if len(m5_today) >= 2:
        # 5分足の終わりに当たる1分足の位置
        ends = []
        j = 0
        for b in m5_today:
            while j < len(today_1m) and (today_1m[j].t - b.t).total_seconds() < 300:
                j += 1
            ends.append(j - 1)
        closes5 = [today_1m[e].c for e in ends]
        vw5 = [vw[e] for e in ends]
        for k in range(max(1, len(ends) - 3), len(ends)):
            if closes5[k - 1] <= vw5[k - 1] and closes5[k] > vw5[k]:
                cross_up = True
            if closes5[k - 1] >= vw5[k - 1] and closes5[k] < vw5[k]:
                cross_down = True

    before = today_1m[:-5] if len(today_1m) > 5 else []
    mom = None
    if len(today_1m) > 5:
        mom = (price / today_1m[-6].c - 1) * 100

    dc = np.array([b.c for b in daily])
    turnovers = [b.c * b.v for b in daily[-20:]]
    tick = tick_size(price, info.topix100)
    spread = (ask - bid) / tick if bid is not None and ask is not None else None

    return Features(
        code=info.code, name=info.name, market=info.market, shortable=info.shortable,
        topix100=info.topix100, as_of=today_1m[-1].t, price=price, prev_close=prev_close,
        change=price - prev_close, change_pct=(price / prev_close - 1) * 100,
        volume=float(a1["v"].sum()), turnover=float((a1["c"] * a1["v"]).sum()), tick=tick,
        spread_ticks=spread,
        m15_sma5=_f(ind.last(s5)), m15_sma25=_f(ind.last(s25)), m15_sma75=_f(ind.last(s75)),
        m15_sma25_slope=_f(slope),
        m5_close=float(a5["c"][-1]), m5_rsi=_f(ind.last(rsi)),
        m5_rsi_prev=_f(rsi[-4]) if len(rsi) >= 4 else None,
        m5_macd_hist=_f(ind.last(hist)), m5_macd_hist_prev=_f(hist[-2]) if len(hist) >= 2 else None,
        m5_atr=_f(ind.last(atr)), m5_vol_ratio=vol_ratio,
        m5_bb_upper=_f(bbu), m5_bb_lower=_f(bbl),
        m5_recent_high=max(b.h for b in hist5) if hist5 else None,
        m5_recent_low=min(b.l for b in hist5) if hist5 else None,
        vwap=_f(vw[-1]), vwap_cross_up=cross_up, vwap_cross_down=cross_down,
        day_high_before=max(b.h for b in before) if before else None,
        day_low_before=min(b.l for b in before) if before else None,
        m1_momentum=_f(mom), change_5min_pct=_f(mom),
        d_sma25=_f(ind.last(ind.sma(dc, 25))), d_sma75=_f(ind.last(ind.sma(dc, 75))),
        prev_high=daily[-1].h, prev_low=daily[-1].l,
        avg_turnover_20d=float(np.mean(turnovers)) if turnovers else None,
        m5_missing=int(getattr(m5_today[-1], "missing", 0)),
    )


PRIOR_DAYS = 4


def load_features(provider: MarketDataProvider, info: StockInfo, session: date, now: datetime) -> Features | None:
    """provider から必要なデータを集めて特徴量を作る。now より後のデータは使わない。"""
    today = provider.intraday(info.code, session, now)
    prior: list[Bar] = []
    d = session
    days: list[date] = []
    for _ in range(PRIOR_DAYS):
        d = previous_trading_day(d)
        days.append(d)
    for d in reversed(days):
        prior += provider.intraday(info.code, d, now)
    daily = provider.daily(info.code, previous_trading_day(session), 80)
    q = provider.quote(info.code, now) if today else None
    return compute_features(info, today, prior, daily, q.bid if q else None, q.ask if q else None)
