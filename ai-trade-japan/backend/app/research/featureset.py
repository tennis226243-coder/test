"""特徴量の定義一覧と計算（先読みなし）。

- 日中（intraday）：5分足が確定した時点 t の特徴量。t までの5分足・前日までの日足・同じ日の指数5分足だけを使う。
- 日次（daily）：その日の大引け後の特徴量。その日までの日足だけを使う。
- 各特徴量は AITJ の構成要素（T/S/I/M）のどれか1つだけに属する（二重計上しない）。
  "-" はどの構成要素にも入れない補助的な特徴量（時刻・曜日）。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time

import numpy as np

from app.core import indicators as ind
from app.core.timeframes import resample
from app.data.providers.base import Bar
from app.research import ta


@dataclass(frozen=True)
class FeatureDef:
    name: str
    scope: str  # intraday / daily
    group: str  # trend / momentum / volatility / flow / relative / market / proprietary / calendar
    component: str  # T / S / I / M / -
    definition: str


def _d(scope: str, rows: list[tuple[str, str, str, str]]) -> list[FeatureDef]:
    return [FeatureDef(n, scope, g, c, d) for n, g, c, d in rows]


INTRADAY_FEATURES: list[FeatureDef] = _d("intraday", [
    ("sma5_dev", "trend", "T", "終値 / SMA5(5分足) − 1"),
    ("sma25_dev", "trend", "T", "終値 / SMA25(5分足) − 1（前日の5分足も使う）"),
    ("ema5_dev", "trend", "T", "終値 / EMA5(5分足) − 1"),
    ("sma5_slope", "trend", "T", "SMA5 / 3本前の SMA5 − 1（移動平均の傾き）"),
    ("cross_5_25", "trend", "T", "SMA5 > SMA25 なら +1、下なら −1（ゴールデン／デッドクロスの状態）"),
    ("adx", "trend", "T", "ADX(14, 5分足)"),
    ("hh_ll", "trend", "T", "直近6本で高値・安値ともに切り上げた本数 − 切り下げた本数"),
    ("ret_1", "momentum", "T", "ln(終値 / 1本前の終値)"),
    ("ret_3", "momentum", "T", "ln(終値 / 3本前の終値)（ROC・モメンタム）"),
    ("ret_6", "momentum", "T", "ln(終値 / 6本前の終値)"),
    ("ret_open", "momentum", "T", "ln(終値 / 当日始値)"),
    ("rsi", "momentum", "T", "RSI(14, 5分足, Wilder)"),
    ("macd", "momentum", "T", "(EMA12 − EMA26) / 終値（5分足）"),
    ("macd_hist", "momentum", "T", "MACD ヒストグラム / 終値（5分足）"),
    ("stoch", "momentum", "T", "ストキャスティクス %K(14, 5分足)"),
    ("cci", "momentum", "T", "CCI(20, 5分足)"),
    ("atr_rel", "volatility", "T", "ATR(14, 5分足) / 終値"),
    ("bb_z", "volatility", "T", "(終値 − SMA20) / 標準偏差20（ボリンジャーバンド内の位置）"),
    ("hv", "volatility", "T", "直近12本の5分足対数収益率の標準偏差（ヒストリカル・ボラティリティ）"),
    ("vol_chg", "volatility", "T", "直近6本の標準偏差 / 直近24本の標準偏差（ボラティリティ変化）"),
    ("gap", "volatility", "T", "ln(当日始値 / 前日終値)（ギャップ率）"),
    ("range_pos", "volatility", "T", "(終値 − 当日安値) / (当日高値 − 当日安値)"),
    ("vwap_dev", "flow", "S", "ln(終値 / 当日VWAP)（VWAP乖離）"),
    ("vol_ratio", "flow", "S", "ln(この足の出来高 / 直前12本の平均出来高)（出来高倍率）"),
    ("cum_turnover_ratio", "flow", "S",
     "ln(当日累計売買代金 / (過去20日の平均売買代金 × 経過時間の割合))。売買代金がない提供元は 終値×出来高"),
    ("vol_price_corr", "flow", "S", "直近12本の |収益率| と出来高の相関（出来高と値動きの関係）"),
    ("vol_at_extreme", "flow", "S", "当日高値更新の足なら +出来高倍率、安値更新なら −出来高倍率、それ以外 0"),
    ("spdi", "proprietary", "S", "SPDI（独自指標。indices.py 参照。重みは等分の初期値）"),
    ("rel_topix", "relative", "I", "ret_open − TOPIX の ret_open（市場に対する相対強度）"),
    ("rel_n225", "relative", "I", "ret_open − 日経平均の ret_open"),
    ("rel_industry", "relative", "I", "ret_open − 同業種の他銘柄の ret_open の平均（同業種がなければ欠損）"),
    ("beta", "relative", "I", "直近24本の5分足収益率の TOPIX に対するベータ"),
    ("corr", "relative", "I", "直近24本の5分足収益率の TOPIX との相関"),
    ("maai", "proprietary", "I", "MAAI（独自指標。市場・業種・個別の方向の一致度）"),
    ("mkt_ret_open", "market", "M", "TOPIX の ln(現在値 / 当日始値)"),
    ("mkt_ret_3", "market", "M", "TOPIX の直近3本の対数収益率"),
    ("d_sma5_dev", "trend", "T", "前日終値 / 日足SMA5 − 1"),
    ("d_sma25_dev", "trend", "T", "前日終値 / 日足SMA25 − 1"),
    ("d_sma75_dev", "trend", "T", "前日終値 / 日足SMA75 − 1"),
    ("d_ret5", "momentum", "T", "日足の5日対数収益率（前日まで）"),
    ("d_ret20", "momentum", "T", "日足の20日対数収益率（前日まで）"),
    ("d_rsi", "momentum", "T", "日足 RSI(14)（前日まで）"),
    ("d_adx", "trend", "T", "日足 ADX(14)（前日まで）"),
    ("d_hv20", "volatility", "T", "日足の20日ヒストリカル・ボラティリティ（前日まで）"),
    ("d_beta60", "relative", "I", "日足60日の TOPIX に対するベータ（前日まで）"),
    ("d_rs20", "relative", "I", "日足20日収益率 − TOPIX の20日収益率（前日まで）"),
    ("mkt_d_ret20", "market", "M", "TOPIX の20日対数収益率（前日まで）"),
    ("tod", "calendar", "-", "9:00 からの経過分 / 390"),
])

DAILY_FEATURES: list[FeatureDef] = _d("daily", [
    ("d_ret1", "momentum", "T", "ln(終値 / 前日終値)"),
    ("d_ret5", "momentum", "T", "5日対数収益率"),
    ("d_ret10", "momentum", "T", "10日対数収益率（ROC10）"),
    ("d_ret20", "momentum", "T", "20日対数収益率"),
    ("d_sma5_dev", "trend", "T", "終値 / SMA5 − 1"),
    ("d_sma25_dev", "trend", "T", "終値 / SMA25 − 1"),
    ("d_sma75_dev", "trend", "T", "終値 / SMA75 − 1"),
    ("d_ema5_dev", "trend", "T", "終値 / EMA5 − 1"),
    ("d_sma5_slope", "trend", "T", "SMA5 / 3日前の SMA5 − 1"),
    ("d_cross_5_25", "trend", "T", "SMA5 > SMA25 なら +1、下なら −1"),
    ("d_cross_25_75", "trend", "T", "SMA25 > SMA75 なら +1、下なら −1"),
    ("d_adx", "trend", "T", "ADX(14)"),
    ("d_hh_ll", "trend", "T", "直近5日で高値・安値ともに切り上げた日数 − 切り下げた日数"),
    ("d_rsi", "momentum", "T", "RSI(14)"),
    ("d_macd", "momentum", "T", "(EMA12 − EMA26) / 終値"),
    ("d_macd_hist", "momentum", "T", "MACD ヒストグラム / 終値"),
    ("d_stoch", "momentum", "T", "ストキャスティクス %K(14)"),
    ("d_cci", "momentum", "T", "CCI(20)"),
    ("d_atr_rel", "volatility", "T", "ATR(14) / 終値"),
    ("d_bb_z", "volatility", "T", "(終値 − SMA20) / 標準偏差20"),
    ("d_hv20", "volatility", "T", "20日ヒストリカル・ボラティリティ"),
    ("d_vol_chg", "volatility", "T", "5日の標準偏差 / 20日の標準偏差"),
    ("d_gap", "volatility", "T", "ln(始値 / 前日終値)"),
    ("d_vol_ratio", "flow", "S", "ln(出来高 / 過去20日の平均出来高)"),
    ("d_turnover_ratio", "flow", "S", "ln(売買代金 / 過去20日の平均)。売買代金がない提供元は 終値×出来高"),
    ("d_vol_price_corr", "flow", "S", "20日の |収益率| と出来高の相関"),
    ("d_vol_at_extreme", "flow", "S", "20日高値更新の日は +出来高倍率、20日安値更新の日は −出来高倍率"),
    ("d_close_pos", "flow", "S", "(終値 − 安値) / (高値 − 安値)（引けの位置）"),
    ("d_spdi", "proprietary", "S", "SPDI（日足版）"),
    ("d_rs5", "relative", "I", "5日収益率 − TOPIX の5日収益率"),
    ("d_rs20", "relative", "I", "20日収益率 − TOPIX の20日収益率"),
    ("d_rel_industry5", "relative", "I", "5日収益率 − 同業種の他銘柄の5日収益率の平均"),
    ("d_beta60", "relative", "I", "60日ベータ（TOPIX）"),
    ("d_corr60", "relative", "I", "60日相関（TOPIX）"),
    ("d_maai", "proprietary", "I", "MAAI（日足版）"),
    ("mkt_d_ret5", "market", "M", "TOPIX の5日対数収益率"),
    ("mkt_d_ret20", "market", "M", "TOPIX の20日対数収益率"),
    ("mkt_d_hv20", "market", "M", "TOPIX の20日ヒストリカル・ボラティリティ"),
    ("n225_d_ret5", "market", "M", "日経平均の5日対数収益率"),
    ("dow", "calendar", "-", "曜日（月=0〜金=4）"),
])

INTRADAY_NAMES = [f.name for f in INTRADAY_FEATURES]
DAILY_NAMES = [f.name for f in DAILY_FEATURES]
FEATURES_BY_NAME = {f.name: f for f in INTRADAY_FEATURES + DAILY_FEATURES}


def names_for(scope: str) -> list[str]:
    return INTRADAY_NAMES if scope == "intraday" else DAILY_NAMES


# ---- 独自指標の部品（indices.py から使う） ----
def spdi_parts(ret: np.ndarray, vol: np.ndarray, turnover: np.ndarray, vwap_dev: np.ndarray,
               n: int) -> np.ndarray:
    """SPDI の4つの Z 値（列）。各 Z は直前 n 個の平均・標準偏差で標準化（その時点の値は含めない）。"""
    with np.errstate(divide="ignore"):
        lv = np.log(np.maximum(vol, 1.0))
        lt = np.log(np.maximum(turnover, 1.0))
    return np.column_stack([ta.past_z(ret, n), ta.past_z(lv, n), ta.past_z(lt, n), ta.past_z(vwap_dev, n)])


SPDI_EQUAL_WEIGHTS = (0.25, 0.25, 0.25, 0.25)


def spdi_from_parts(z: np.ndarray, w=SPDI_EQUAL_WEIGHTS, signed: bool = True) -> np.ndarray:
    """SPDI = w1·Z(価格変化) + w2·Z(出来高) + w3·Z(売買代金) + w4·Z(VWAP乖離)。

    signed=True（既定）：出来高・売買代金の Z に価格変化の符号を掛ける（「どちら向きの圧力か」を表す）。
    仕様書の式そのまま（符号なし）は signed=False。どちらを使うかは検証で決める（研究エンジンで両方を比較）。
    """
    zp, zv, zt, zw = z[:, 0], z[:, 1], z[:, 2], z[:, 3]
    s = np.sign(zp) if signed else 1.0
    return w[0] * zp + w[1] * zv * s + w[2] * zt * s + w[3] * zw


def maai(stock_dir: np.ndarray, mkt_dir: np.ndarray, ind_dir: np.ndarray, corr: np.ndarray) -> np.ndarray:
    """MAAI（市場・業種・個別の方向一致度、−100〜+100）。

    各方向 d = tanh(収益率 / その標準偏差)。業種が欠損なら市場と個別の2つで計算する。
    MAAI = 100 × 平均(d) × 一致度、一致度 = (1 + max(0, 相関)) / 2（相関が欠損なら 0.5）。
    """
    dirs = np.column_stack([stock_dir, mkt_dir, ind_dir])
    cnt = (~np.isnan(dirs)).sum(axis=1)
    mean = np.where(cnt > 0, np.nansum(dirs, axis=1) / np.maximum(cnt, 1), np.nan)
    mean = np.where(np.isnan(stock_dir), np.nan, mean)
    agree = np.where(np.isnan(corr), 0.5, (1 + np.maximum(0.0, np.nan_to_num(corr))) / 2)
    return 100 * mean * agree


# ---- 日中の特徴量 ----
@dataclass
class DayBars:
    """1銘柄1日分の5分足（確定済み）とその日の始値。"""
    bars: list[Bar]
    t: list[datetime]
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    v: np.ndarray
    va: np.ndarray  # 売買代金（なければ 終値×出来高）
    day_open: float
    complete: np.ndarray  # 欠けのない確定足か

    @classmethod
    def from_1m(cls, bars_1m: list[Bar], now: datetime | None = None) -> DayBars | None:
        if not bars_1m:
            return None
        m5 = resample(bars_1m, 5, drop_incomplete=True, now=now)
        if not m5:
            return None
        a = ind.arrays(m5)
        va = np.array([b.va if b.va is not None else b.c * b.v for b in m5], dtype=float)
        comp = np.array([getattr(b, "complete", True) for b in m5], dtype=bool)
        return cls(m5, [b.t for b in m5], a["o"], a["h"], a["l"], a["c"], a["v"], va, bars_1m[0].o, comp)


def _dir(x: np.ndarray, sd: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.tanh(x / sd)
    r[~np.isfinite(r)] = np.nan
    return r


def _daily_context(daily: list[Bar], idx_daily: list[Bar]) -> dict[str, float]:
    """前日までの日足から作る日中用の特徴量（日足の最後の足 = 前日）。"""
    out = {k: np.nan for k in ("d_sma5_dev", "d_sma25_dev", "d_sma75_dev", "d_ret5", "d_ret20", "d_rsi",
                               "d_adx", "d_hv20", "d_beta60", "d_rs20", "mkt_d_ret20")}
    if len(daily) < 2:
        return out
    a = ind.arrays(daily)
    c = a["c"]
    last = c[-1]
    for n in (5, 25, 75):
        s = ind.sma(c, n)
        out[f"d_sma{n}_dev"] = last / s[-1] - 1 if not np.isnan(s[-1]) else np.nan
    lr = ta.log_ret(c)
    out["d_ret5"] = float(np.log(last / c[-6])) if len(c) > 5 else np.nan
    out["d_ret20"] = float(np.log(last / c[-21])) if len(c) > 20 else np.nan
    out["d_rsi"] = ind.last(ind.rsi(c, 14)) or np.nan
    out["d_adx"] = ind.last(ta.adx(a["h"], a["l"], c, 14)) or np.nan
    out["d_hv20"] = ind.last(ta.roll_std(lr, 20)) or np.nan
    if len(idx_daily) >= 2:
        ic = np.array([b.c for b in idx_daily])
        idx_by_t = {b.t.date(): b.c for b in idx_daily}
        aligned = np.array([idx_by_t.get(b.t.date(), np.nan) for b in daily])
        _, beta = ta.roll_corr_beta(lr, ta.log_ret(aligned), 60)
        out["d_beta60"] = ind.last(beta) or np.nan
        if len(ic) > 20:
            out["mkt_d_ret20"] = float(np.log(ic[-1] / ic[-21]))
            if not np.isnan(out["d_ret20"]):
                out["d_rs20"] = out["d_ret20"] - out["mkt_d_ret20"]
    return out


def intraday_matrix(today: DayBars, prev: DayBars | None, daily: list[Bar], topix: DayBars | None,
                    n225: DayBars | None, topix_prev: DayBars | None, topix_daily: list[Bar],
                    peers_ret_open: np.ndarray | None, avg_turnover20: float | None) -> np.ndarray:
    """当日の各5分足の時点の特徴量（行 = 当日の足、列 = INTRADAY_NAMES）。

    daily は前日までの日足。peers_ret_open は同業種の他銘柄の ret_open の平均（当日の足と同じ並び）。
    指数の5分足は銘柄の足と時刻でそろえる（ない時刻は欠損）。
    """
    n = len(today.c)
    k = len(prev.c) if prev else 0
    cat = lambda name: np.concatenate([getattr(prev, name), getattr(today, name)]) if prev else getattr(today, name)  # noqa: E731
    o, h, l, c, v, va = (cat(x) for x in ("o", "h", "l", "c", "v", "va"))
    sl = slice(k, k + n)
    F: dict[str, np.ndarray] = {}
    sma5, sma25 = ind.sma(c, 5), ind.sma(c, 25)
    with np.errstate(divide="ignore", invalid="ignore"):
        F["sma5_dev"] = (c / sma5 - 1)[sl]
        F["sma25_dev"] = (c / sma25 - 1)[sl]
        F["ema5_dev"] = (c / ind.ema(c, 5) - 1)[sl]
        F["sma5_slope"] = (sma5 / ta.shift(sma5, 3) - 1)[sl]
    F["cross_5_25"] = np.where(np.isnan(sma25), np.nan, np.sign(sma5 - sma25))[sl]
    F["adx"] = ta.adx(h, l, c, 14)[sl]
    F["hh_ll"] = ta.higher_highs(h, l, 6)[sl]
    lr = ta.log_ret(c)
    F["ret_1"] = lr[sl]
    F["ret_3"] = ta.log_ret(c, 3)[sl]
    F["ret_6"] = ta.log_ret(c, 6)[sl]
    ret_open = np.log(today.c / today.day_open)
    F["ret_open"] = ret_open
    F["rsi"] = ind.rsi(c, 14)[sl]
    line, _, hist = ind.macd(c)
    F["macd"] = (line / c)[sl]
    F["macd_hist"] = (hist / c)[sl]
    F["stoch"] = ta.stoch_k(h, l, c, 14)[sl]
    F["cci"] = ta.cci(h, l, c, 20)[sl]
    F["atr_rel"] = (ind.atr(h, l, c, 14) / c)[sl]
    mid = ind.sma(c, 20)
    sd20 = ta.roll_std(c, 20)
    with np.errstate(divide="ignore", invalid="ignore"):
        F["bb_z"] = ((c - mid) / sd20)[sl]
        hv12 = ta.roll_std(lr, 12)
        F["hv"] = hv12[sl]
        F["vol_chg"] = (ta.roll_std(lr, 6) / ta.roll_std(lr, 24))[sl]
    prev_close = daily[-1].c if daily else np.nan
    F["gap"] = np.full(n, np.log(today.day_open / prev_close) if daily else np.nan)
    hi = np.maximum.accumulate(today.h)
    lo = np.minimum.accumulate(today.l)
    with np.errstate(divide="ignore", invalid="ignore"):
        F["range_pos"] = np.where(hi > lo, (today.c - lo) / (hi - lo), 0.5)
    vw = ind.vwap(today.h, today.l, today.c, today.v)
    vwap_dev = np.log(today.c / vw)
    F["vwap_dev"] = vwap_dev
    with np.errstate(divide="ignore", invalid="ignore"):
        vr = np.log(np.maximum(v, 1) / ta.shift(ta.roll_mean(np.maximum(v, 1), 12), 1))
    F["vol_ratio"] = vr[sl]
    elapsed = np.array([_elapsed_frac(t) for t in today.t])
    cum_to = np.cumsum(today.va)
    if avg_turnover20 and avg_turnover20 > 0:
        with np.errstate(divide="ignore", invalid="ignore"):
            F["cum_turnover_ratio"] = np.log(np.maximum(cum_to, 1) / (avg_turnover20 * elapsed))
    else:
        F["cum_turnover_ratio"] = np.full(n, np.nan)
    absr = np.abs(np.nan_to_num(lr))
    vpc, _ = ta.roll_corr_beta(v.astype(float), absr, 12)
    F["vol_price_corr"] = vpc[sl]
    new_hi = np.concatenate([[False], today.h[1:] > np.maximum.accumulate(today.h)[:-1]])
    new_lo = np.concatenate([[False], today.l[1:] < np.minimum.accumulate(today.l)[:-1]])
    F["vol_at_extreme"] = np.where(new_hi, F["vol_ratio"], np.where(new_lo, -F["vol_ratio"], 0.0))
    if prev:
        prev_vwap_dev = np.log(prev.c / ind.vwap(prev.h, prev.l, prev.c, prev.v))
        z = spdi_parts(lr, v, va, np.concatenate([prev_vwap_dev, vwap_dev]), 24)
    else:
        z = spdi_parts(lr, v, va, vwap_dev, 24)
    F["spdi"] = spdi_from_parts(z)[sl]

    # 指数（時刻でそろえる）
    def align(idx: DayBars | None, idx_prev: DayBars | None = None) -> tuple[np.ndarray, np.ndarray]:
        if idx is None:
            return np.full(n, np.nan), np.full(n + k, np.nan)
        m = dict(zip(idx.t, idx.c))
        today_c = np.array([m.get(t, np.nan) for t in today.t])
        if prev is not None:
            mp = dict(zip(idx_prev.t, idx_prev.c)) if idx_prev else {}
            prev_c = np.array([mp.get(t, np.nan) for t in prev.t])
            return np.log(today_c / idx.day_open), np.concatenate([prev_c, today_c])
        return np.log(today_c / idx.day_open), today_c
    tx_open, tx_all = align(topix, topix_prev)
    nk_open, _ = align(n225)
    F["rel_topix"] = ret_open - tx_open
    F["rel_n225"] = ret_open - nk_open
    F["rel_industry"] = ret_open - peers_ret_open if peers_ret_open is not None else np.full(n, np.nan)
    tx_lr = ta.log_ret(tx_all)
    corr, beta = ta.roll_corr_beta(lr, tx_lr, 24)
    F["beta"] = beta[sl]
    F["corr"] = corr[sl]
    F["mkt_ret_open"] = tx_open
    F["mkt_ret_3"] = ta.log_ret(tx_all, 3)[sl]
    # MAAI：方向は ret_open をその銘柄（指数）の5分足ボラティリティ × √経過本数 で割って tanh
    steps = np.sqrt(np.arange(1, n + 1))
    s_dir = _dir(ret_open, hv12[sl] * steps)
    tx_hv = ta.roll_std(tx_lr, 12)[sl]
    m_dir = _dir(tx_open, tx_hv * steps)
    i_dir = _dir(peers_ret_open, hv12[sl] * steps) if peers_ret_open is not None else np.full(n, np.nan)
    F["maai"] = maai(s_dir, m_dir, i_dir, corr[sl])
    ctx = _daily_context(daily, topix_daily)
    for key, val in ctx.items():
        F[key] = np.full(n, val)
    F["tod"] = np.array([(t.hour * 60 + t.minute - 540) / 390 for t in today.t])
    return np.column_stack([np.asarray(F[name], dtype=float) for name in INTRADAY_NAMES])


def _elapsed_frac(t: datetime) -> float:
    """5分足 t が終わった時点での、取引時間（300分）のうち経過した割合。"""
    m = t.hour * 60 + t.minute + 5
    am = min(max(m - 540, 0), 150)
    pm = min(max(m - 750, 0), 150)
    return max((am + pm) / 300, 1 / 300)


# ---- 日次の特徴量 ----
def daily_matrix(daily: list[Bar], topix: list[Bar], n225: list[Bar],
                 peers_ret5: np.ndarray | None) -> np.ndarray:
    """日足の各日の大引け後の特徴量（行 = daily の各日、列 = DAILY_NAMES）。

    topix・n225 は日付でそろえる。peers_ret5 は同業種の他銘柄の5日収益率の平均（daily と同じ並び）。
    """
    a = ind.arrays(daily)
    o, h, l, c, v = a["o"], a["h"], a["l"], a["c"], a["v"]
    va = np.array([b.va if b.va is not None else b.c * b.v for b in daily], dtype=float)
    n = len(c)
    F: dict[str, np.ndarray] = {}
    lr = ta.log_ret(c)
    F["d_ret1"] = lr
    for k in (5, 10, 20):
        F[f"d_ret{k}"] = ta.log_ret(c, k)
    with np.errstate(divide="ignore", invalid="ignore"):
        for k in (5, 25, 75):
            F[f"d_sma{k}_dev"] = c / ind.sma(c, k) - 1
        F["d_ema5_dev"] = c / ind.ema(c, 5) - 1
        s5 = ind.sma(c, 5)
        F["d_sma5_slope"] = s5 / ta.shift(s5, 3) - 1
    s25, s75 = ind.sma(c, 25), ind.sma(c, 75)
    F["d_cross_5_25"] = np.where(np.isnan(s25), np.nan, np.sign(s5 - s25))
    F["d_cross_25_75"] = np.where(np.isnan(s75), np.nan, np.sign(s25 - s75))
    F["d_adx"] = ta.adx(h, l, c, 14)
    F["d_hh_ll"] = ta.higher_highs(h, l, 5)
    F["d_rsi"] = ind.rsi(c, 14)
    line, _, hist = ind.macd(c)
    F["d_macd"] = line / c
    F["d_macd_hist"] = hist / c
    F["d_stoch"] = ta.stoch_k(h, l, c, 14)
    F["d_cci"] = ta.cci(h, l, c, 20)
    F["d_atr_rel"] = ind.atr(h, l, c, 14) / c
    with np.errstate(divide="ignore", invalid="ignore"):
        F["d_bb_z"] = (c - ind.sma(c, 20)) / ta.roll_std(c, 20)
        F["d_hv20"] = ta.roll_std(lr, 20)
        F["d_vol_chg"] = ta.roll_std(lr, 5) / F["d_hv20"]
        F["d_gap"] = np.log(o / ta.shift(c, 1))
        F["d_vol_ratio"] = np.log(np.maximum(v, 1) / ta.shift(ta.roll_mean(np.maximum(v, 1), 20), 1))
        F["d_turnover_ratio"] = np.log(np.maximum(va, 1) / ta.shift(ta.roll_mean(np.maximum(va, 1), 20), 1))
        F["d_close_pos"] = np.where(h > l, (c - l) / (h - l), 0.5)
    vpc, _ = ta.roll_corr_beta(v.astype(float), np.abs(np.nan_to_num(lr)), 20)
    F["d_vol_price_corr"] = vpc
    hi20 = ta.shift(ta.roll_max(h, 20), 1)
    lo20 = ta.shift(ta.roll_min(l, 20), 1)
    F["d_vol_at_extreme"] = np.where(h > hi20, F["d_vol_ratio"], np.where(l < lo20, -F["d_vol_ratio"], 0.0))
    vwap_proxy = np.log(c / ((h + l + c) / 3))
    F["d_spdi"] = spdi_from_parts(spdi_parts(lr, v, va, vwap_proxy, 20))

    def align(idx: list[Bar]) -> np.ndarray:
        m = {b.t.date(): b.c for b in idx}
        return np.array([m.get(b.t.date(), np.nan) for b in daily])
    tx = align(topix)
    nk = align(n225)
    tx_lr = ta.log_ret(tx)
    F["d_rs5"] = F["d_ret5"] - ta.log_ret(tx, 5)
    F["d_rs20"] = F["d_ret20"] - ta.log_ret(tx, 20)
    F["d_rel_industry5"] = F["d_ret5"] - peers_ret5 if peers_ret5 is not None else np.full(n, np.nan)
    corr, beta = ta.roll_corr_beta(lr, tx_lr, 60)
    F["d_beta60"] = beta
    F["d_corr60"] = corr
    hv = F["d_hv20"]
    s_dir = _dir(F["d_ret5"], hv * np.sqrt(5))
    m_dir = _dir(ta.log_ret(tx, 5), ta.roll_std(tx_lr, 20) * np.sqrt(5))
    i_dir = _dir(peers_ret5, hv * np.sqrt(5)) if peers_ret5 is not None else np.full(n, np.nan)
    corr20, _ = ta.roll_corr_beta(lr, tx_lr, 20)
    F["d_maai"] = maai(s_dir, m_dir, i_dir, corr20)
    F["mkt_d_ret5"] = ta.log_ret(tx, 5)
    F["mkt_d_ret20"] = ta.log_ret(tx, 20)
    F["mkt_d_hv20"] = ta.roll_std(tx_lr, 20)
    F["n225_d_ret5"] = ta.log_ret(nk, 5)
    F["dow"] = np.array([b.t.weekday() for b in daily], dtype=float)
    M = np.column_stack([np.asarray(F[name], dtype=float) for name in DAILY_NAMES])
    M[~np.isfinite(M)] = np.nan
    return M


def session_half(t: datetime) -> int:
    return 0 if t.time() < time(12, 0) else 1


def day_key(d: date) -> int:
    return d.toordinal()


# 画面表示用の短い名前
SHORT_LABELS: dict[str, str] = {
    "sma5_dev": "5本移動平均との乖離", "sma25_dev": "25本移動平均との乖離", "ema5_dev": "EMA5との乖離",
    "sma5_slope": "移動平均の傾き", "cross_5_25": "移動平均の上下（5/25）", "adx": "ADX（トレンドの強さ）",
    "hh_ll": "高値・安値の切り上げ", "ret_1": "直前5分の値動き", "ret_3": "直近15分の値動き",
    "ret_6": "直近30分の値動き", "ret_open": "始値からの値動き", "rsi": "RSI", "macd": "MACD",
    "macd_hist": "MACDヒストグラム", "stoch": "ストキャスティクス", "cci": "CCI", "atr_rel": "ATR（値幅）",
    "bb_z": "ボリンジャーバンド内の位置", "hv": "ボラティリティ", "vol_chg": "ボラティリティの変化",
    "gap": "寄り付きのギャップ", "range_pos": "当日の値幅内の位置", "vwap_dev": "VWAP乖離",
    "vol_ratio": "出来高倍率", "cum_turnover_ratio": "売買代金（平常比）", "vol_price_corr": "出来高と値動きの関係",
    "vol_at_extreme": "高値・安値更新時の出来高", "spdi": "SPDI（需給圧力）", "rel_topix": "TOPIXに対する強さ",
    "rel_n225": "日経平均に対する強さ", "rel_industry": "同業種に対する強さ", "beta": "ベータ（TOPIX）",
    "corr": "TOPIXとの連動", "maai": "MAAI（市場・業種との一致）", "mkt_ret_open": "TOPIXの当日の値動き",
    "mkt_ret_3": "TOPIXの直近15分", "d_sma5_dev": "日足5日線との乖離", "d_sma25_dev": "日足25日線との乖離",
    "d_sma75_dev": "日足75日線との乖離", "d_ret5": "5日の値動き", "d_ret20": "20日の値動き",
    "d_rsi": "日足RSI", "d_adx": "日足ADX", "d_hv20": "日足ボラティリティ", "d_beta60": "60日ベータ",
    "d_rs20": "20日の対TOPIX強さ", "mkt_d_ret20": "TOPIXの20日の値動き", "tod": "時刻",
    "d_ret1": "当日の値動き", "d_ret10": "10日の値動き", "d_ema5_dev": "日足EMA5との乖離",
    "d_sma5_slope": "日足移動平均の傾き", "d_cross_5_25": "日足の移動平均の上下（5/25）",
    "d_cross_25_75": "日足の移動平均の上下（25/75）", "d_hh_ll": "日足の高値・安値の切り上げ",
    "d_macd": "日足MACD", "d_macd_hist": "日足MACDヒストグラム", "d_stoch": "日足ストキャスティクス",
    "d_cci": "日足CCI", "d_atr_rel": "日足ATR", "d_bb_z": "日足ボリンジャーバンド内の位置",
    "d_vol_chg": "日足ボラティリティの変化", "d_gap": "当日のギャップ", "d_vol_ratio": "日足の出来高倍率",
    "d_turnover_ratio": "日足の売買代金倍率", "d_vol_price_corr": "日足の出来高と値動きの関係",
    "d_vol_at_extreme": "20日高値・安値更新時の出来高", "d_close_pos": "引けの位置", "d_spdi": "SPDI（日足）",
    "d_rs5": "5日の対TOPIX強さ", "d_rel_industry5": "5日の対同業種強さ", "d_corr60": "60日のTOPIXとの連動",
    "d_maai": "MAAI（日足）", "mkt_d_ret5": "TOPIXの5日の値動き", "mkt_d_hv20": "TOPIXのボラティリティ",
    "n225_d_ret5": "日経平均の5日の値動き", "dow": "曜日",
}
