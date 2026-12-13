"""学習・検証用のデータセット作成（先読みなし）。

予測期間（horizon）と目的変数：
- 5m / 15m / 30m：5分足 1 / 3 / 6 本先の終値。前場・後場をまたぐものは作らない（昼休みを挟むと時間の意味が変わるため）。
- close：当日の終値（大引け）。
- 1d / 5d：1 / 5 営業日後の終値（基準は当日の終値。日足から作る）。
目的変数は対数収益率 R = ln(P(t+h) / P(t))。あわせて期間中の最大上昇（MFE）・最大下落（MAE）も作る。

欠けのある足を含む時点は使わない（補完しない）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import numpy as np

from app.data.market import JST, is_trading_day, previous_trading_day
from app.data.providers.base import Bar, MarketDataProvider, ProviderError
from app.research import featureset as fs
from app.research.sectors import peers, sector_of

INTRADAY_HORIZONS: dict[str, int | None] = {"5m": 1, "15m": 3, "30m": 6, "close": None}
DAILY_HORIZONS: dict[str, int] = {"1d": 1, "5d": 5}
HORIZONS = list(INTRADAY_HORIZONS) + list(DAILY_HORIZONS)
HORIZON_LABELS = {"5m": "5分後", "15m": "15分後", "30m": "30分後", "close": "当日終値",
                  "1d": "翌営業日終値", "5d": "5営業日後終値"}
HORIZON_GROUP = {"5m": "超短期", "15m": "超短期", "30m": "デイトレ", "close": "デイトレ",
                 "1d": "翌営業日", "5d": "数営業日"}
LAST_DECISION = time(15, 0)  # 日中の予測はこの時刻までの足で作る（既存の売買ロジックの新規締切と同じ）


def scope_of(h: str) -> str:
    return "intraday" if h in INTRADAY_HORIZONS else "daily"


@dataclass
class Dataset:
    scope: str
    names: list[str]
    X: np.ndarray
    day: np.ndarray  # 日付の序数（date.toordinal）
    t: np.ndarray  # 時点（UNIX 秒）
    code: np.ndarray
    sector: np.ndarray
    shortable: np.ndarray
    price: np.ndarray
    sigma: np.ndarray  # 1期間あたりの収益率の標準偏差の目安（範囲の計算用）
    regime_trend: np.ndarray
    regime_vol: np.ndarray
    targets: dict[str, np.ndarray] = field(default_factory=dict)
    mfe: dict[str, np.ndarray] = field(default_factory=dict)
    mae: dict[str, np.ndarray] = field(default_factory=dict)
    steps: dict[str, np.ndarray] = field(default_factory=dict)  # 予測期間の長さ（5分足の本数・営業日数）

    def __len__(self) -> int:
        return len(self.day)

    def subset(self, mask: np.ndarray) -> Dataset:
        return Dataset(self.scope, self.names, self.X[mask], self.day[mask], self.t[mask], self.code[mask],
                       self.sector[mask], self.shortable[mask], self.price[mask], self.sigma[mask],
                       self.regime_trend[mask], self.regime_vol[mask],
                       {k: v[mask] for k, v in self.targets.items()}, {k: v[mask] for k, v in self.mfe.items()},
                       {k: v[mask] for k, v in self.mae.items()}, {k: v[mask] for k, v in self.steps.items()})


def market_regime(topix_daily_before: list[Bar]) -> tuple[str, str]:
    """前日までの TOPIX 日足から相場の局面を決める（その日の値は使わない）。"""
    c = np.array([b.c for b in topix_daily_before], dtype=float)
    if len(c) < 41:
        return "不明", "不明"
    r20 = np.log(c[-1] / c[-21])
    trend = "上昇" if r20 > 0.02 else "下落" if r20 < -0.02 else "もみ合い"
    lr = np.diff(np.log(c))
    hv = np.array([lr[max(0, i - 20):i].std() for i in range(20, len(lr) + 1)])
    vol = "高ボラ" if hv[-1] > np.median(hv[-120:]) else "低ボラ"
    return trend, vol


def _safe_intraday(src: MarketDataProvider, code: str, d: date, now: datetime, index: bool = False) -> list[Bar]:
    try:
        return src.index_intraday(code, d, now) if index else src.intraday(code, d, now)
    except (ProviderError, KeyError, ValueError):
        return []


def _end_of(d: date) -> datetime:
    return datetime.combine(d, time(16, 0), JST)


class _Builder:
    def __init__(self, scope: str):
        self.scope = scope
        self.rows: dict[str, list] = {k: [] for k in ("X", "day", "t", "code", "sector", "shortable", "price",
                                                       "sigma", "rt", "rv")}
        hs = INTRADAY_HORIZONS if scope == "intraday" else DAILY_HORIZONS
        self.tg = {h: [] for h in hs}
        self.mfe = {h: [] for h in hs}
        self.mae = {h: [] for h in hs}
        self.steps = {h: [] for h in hs}

    def add(self, X, day, t, code, sector, shortable, price, sigma, rt, rv, tg, mfe, mae, steps) -> None:
        n = len(X)
        r = self.rows
        r["X"].append(X)
        r["day"].append(np.full(n, day))
        r["t"].append(t)
        for k, v in (("code", code), ("sector", sector or ""), ("shortable", shortable), ("rt", rt), ("rv", rv)):
            r[k].append(np.full(n, v))
        r["price"].append(price)
        r["sigma"].append(sigma)
        for h in self.tg:
            self.tg[h].append(tg[h])
            self.mfe[h].append(mfe[h])
            self.mae[h].append(mae[h])
            self.steps[h].append(steps[h])

    def build(self) -> Dataset:
        names = fs.names_for(self.scope)
        r = self.rows
        if not r["X"]:
            empty = np.zeros(0)
            return Dataset(self.scope, names, np.zeros((0, len(names))), empty, empty, empty.astype(str),
                           empty.astype(str), empty.astype(bool), empty, empty, empty.astype(str), empty.astype(str),
                           {h: empty for h in self.tg}, {h: empty for h in self.tg}, {h: empty for h in self.tg},
                           {h: empty for h in self.tg})
        cat = np.concatenate
        return Dataset(self.scope, names, np.vstack(r["X"]), cat(r["day"]).astype(int), cat(r["t"]).astype(float),
                       cat(r["code"]), cat(r["sector"]), cat(r["shortable"]).astype(bool), cat(r["price"]),
                       cat(r["sigma"]), cat(r["rt"]), cat(r["rv"]),
                       {h: cat(v) for h, v in self.tg.items()}, {h: cat(v) for h, v in self.mfe.items()},
                       {h: cat(v) for h, v in self.mae.items()}, {h: cat(v) for h, v in self.steps.items()})


def _intraday_targets(day: fs.DayBars, idx: np.ndarray, day_close: float):
    c, h, l, t = day.c, day.h, day.l, day.t
    tg, mfe, mae, steps = {}, {}, {}, {}
    for hz, k in INTRADAY_HORIZONS.items():
        r = np.full(len(idx), np.nan)
        up = np.full(len(idx), np.nan)
        dn = np.full(len(idx), np.nan)
        st = np.full(len(idx), np.nan)
        for j, i in enumerate(idx):
            if k is None:
                end = len(c) - 1
                if end <= i:
                    continue
                r[j] = np.log(day_close / c[i])
            else:
                end = i + k
                if end >= len(c) or fs.session_half(t[end]) != fs.session_half(t[i]) \
                        or t[end] - t[i] != timedelta(minutes=5 * k):
                    continue
                r[j] = np.log(c[end] / c[i])
            up[j] = np.log(h[i + 1:end + 1].max() / c[i])
            dn[j] = np.log(l[i + 1:end + 1].min() / c[i])
            st[j] = end - i
        tg[hz], mfe[hz], mae[hz], steps[hz] = r, up, dn, st
    return tg, mfe, mae, steps


def build_intraday(src: MarketDataProvider, codes: list[str], days: list[date], step: int = 3,
                   index_code: str = "TOPIX") -> Dataset:
    """日中の予測用データセット。step 本ごとの5分足の時点を使う（同じ日の隣り合う時点は強く相関するため間引く）。"""
    b = _Builder("intraday")
    if not days:
        return b.build()
    first, last = days[0], days[-1]
    span = _n_trading(first, last) + 120
    infos = {c: src.stock(c) for c in codes}
    daily = {c: _safe_daily(src, c, last, span) for c in codes}
    tx_daily = _safe_daily(src, index_code, last, span, index=True)
    prev_bars: dict[str, fs.DayBars | None] = {}
    prev_tx: fs.DayBars | None = None
    pd0 = previous_trading_day(first)
    for c in codes:
        prev_bars[c] = fs.DayBars.from_1m(_safe_intraday(src, c, pd0, _end_of(pd0)))
    prev_tx = fs.DayBars.from_1m(_safe_intraday(src, index_code, pd0, _end_of(pd0), True))
    for d in days:
        now = _end_of(d)
        raw = {c: _safe_intraday(src, c, d, now) for c in codes}
        bars = {c: fs.DayBars.from_1m(raw[c]) for c in codes}
        tx = fs.DayBars.from_1m(_safe_intraday(src, index_code, d, now, True))
        nk = fs.DayBars.from_1m(_safe_intraday(src, "N225", d, now, True))
        tx_before = [x for x in tx_daily if x.t.date() < d]
        rt, rv = market_regime(tx_before)
        ro = {c: dict(zip(bb.t, np.log(bb.c / bb.day_open))) for c, bb in bars.items() if bb}
        for c in codes:
            today = bars[c]
            info = infos[c]
            if today is None or info is None or len(today.c) < 4:
                prev_bars[c] = today
                continue
            dly = [x for x in daily[c] if x.t.date() < d]
            if len(dly) < 30:
                prev_bars[c] = today
                continue
            pr = [ro[p] for p in peers(c, codes) if p in ro]
            peer_ro = None
            if pr:
                mat = np.array([[m.get(t, np.nan) for t in today.t] for m in pr])
                cnt = (~np.isnan(mat)).sum(axis=0)
                peer_ro = np.where(cnt > 0, np.nansum(mat, axis=0) / np.maximum(cnt, 1), np.nan)
            to = [x.va if x.va is not None else x.c * x.v for x in dly[-20:]]
            X = fs.intraday_matrix(today, prev_bars[c], dly, tx, nk, prev_tx, tx_before, peer_ro,
                                   float(np.mean(to)) if to else None)
            idx = np.array([i for i in range(2, len(today.c), step)
                            if today.t[i].time() <= LAST_DECISION and today.complete[:i + 1].all()], dtype=int)
            if len(idx):
                tg, mfe, mae, st = _intraday_targets(today, idx, raw[c][-1].c)
                hv = X[idx, fs.INTRADAY_NAMES.index("hv")]
                b.add(X[idx], d.toordinal(), np.array([today.t[i].timestamp() for i in idx]), c, sector_of(c),
                      info.shortable, today.c[idx], hv, rt, rv, tg, mfe, mae, st)
            prev_bars[c] = today
        prev_tx = tx
    return b.build()


def _safe_daily(src: MarketDataProvider, code: str, end: date, days: int, index: bool = False) -> list[Bar]:
    """日足を days 本まで。提供元にある期間が短ければ、取れる範囲まで本数を減らす。"""
    while days >= 20:
        try:
            return src.index_daily(code, end, days) if index else src.daily(code, end, days)
        except ValueError:  # サンプルの範囲外など
            days = int(days * 0.8)
        except (ProviderError, KeyError):
            return []
    return []


def _n_trading(a: date, b: date) -> int:
    return sum(1 for i in range((b - a).days + 1) if is_trading_day(a + timedelta(days=i)))


def build_daily(src: MarketDataProvider, codes: list[str], start: date, end: date, warmup: int = 80,
                index_code: str = "TOPIX") -> Dataset:
    """日次（1d・5d）の予測用データセット。行は start〜end の各営業日の大引け後の時点。"""
    b = _Builder("daily")
    span = _n_trading(start, end) + warmup + 10
    tx = _safe_daily(src, index_code, end, span, True)
    nk = _safe_daily(src, "N225", end, span, True)
    daily = {c: _safe_daily(src, c, end, span) for c in codes}
    ret5 = {}
    for c, bars in daily.items():
        if len(bars) > 5:
            cc = np.array([x.c for x in bars])
            r = np.full(len(cc), np.nan)
            r[5:] = np.log(cc[5:] / cc[:-5])
            ret5[c] = dict(zip([x.t.date() for x in bars], r))
    for c in codes:
        bars = daily[c]
        info = src.stock(c)
        if info is None or len(bars) < warmup + 6:
            continue
        pr = [ret5[p] for p in peers(c, codes) if p in ret5]
        peer5 = None
        if pr:
            mat = np.array([[m.get(x.t.date(), np.nan) for x in bars] for m in pr])
            cnt = (~np.isnan(mat)).sum(axis=0)
            peer5 = np.where(cnt > 0, np.nansum(mat, axis=0) / np.maximum(cnt, 1), np.nan)
        X = fs.daily_matrix(bars, tx, nk, peer5)
        cc = np.array([x.c for x in bars])
        hh = np.array([x.h for x in bars])
        ll = np.array([x.l for x in bars])
        dates = [x.t.date() for x in bars]
        for i in range(warmup, len(bars)):
            d = dates[i]
            if d < start or d > end:
                continue
            tg, mfe, mae, st = {}, {}, {}, {}
            for hz, k in DAILY_HORIZONS.items():
                j = i + k
                ok = j < len(bars)
                tg[hz] = np.array([np.log(cc[j] / cc[i]) if ok else np.nan])
                mfe[hz] = np.array([np.log(hh[i + 1:j + 1].max() / cc[i]) if ok else np.nan])
                mae[hz] = np.array([np.log(ll[i + 1:j + 1].min() / cc[i]) if ok else np.nan])
                st[hz] = np.array([float(k) if ok else np.nan])
            rt, rv = market_regime([x for x in tx if x.t.date() <= d])
            b.add(X[i:i + 1], d.toordinal(), np.array([_end_of(d).timestamp()]), c, sector_of(c), info.shortable,
                  cc[i:i + 1], X[i:i + 1, fs.DAILY_NAMES.index("d_hv20")], rt, rv, tg, mfe, mae, st)
    return b.build()
