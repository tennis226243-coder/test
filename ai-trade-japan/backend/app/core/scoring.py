"""AI スコア（100点）の計算。すべてプログラムで計算し、根拠の文章も数値から作る。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.core.features import Features
from app.core.settings_model import Mode, Settings

Direction = Literal["buy", "sell"]
Label = Literal["強い候補", "候補", "様子見"]

MAX = {"trend": 20, "vwap": 20, "volume": 20, "momentum": 15, "pattern": 15, "liquidity": 10}
COMPONENT_NAMES = {
    "trend": "トレンド・移動平均", "vwap": "VWAP", "volume": "出来高・売買代金",
    "momentum": "RSI・MACD", "pattern": "ブレイクアウト・押し目", "liquidity": "流動性・スプレッド",
}
TRIGGER_NAMES = {
    "breakout": "ブレイクアウト", "vwap_cross": "VWAP突破", "volume_surge": "出来高急増",
    "pullback_buy": "押し目買い", "rally_sell": "戻り売り", "trend_reversal": "トレンド転換",
    "momentum_change": "勢いの変化",
}


@dataclass
class Gate:
    key: str
    label: str
    passed: bool


@dataclass
class ScoreResult:
    direction: Direction
    total: int
    components: dict[str, float]
    reasons: list[str]
    triggers: list[str]
    gates: list[Gate] = field(default_factory=list)


def _yen(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x:,.1f}" if x < 1000 and x != int(x) else f"{x:,.0f}"


def _clip(x: float, hi: float) -> float:
    return max(0.0, min(hi, x))


def score(f: Features, direction: Direction, settings: Settings) -> ScoreResult:
    s = 1 if direction == "buy" else -1
    up = direction == "buy"
    comp: dict[str, float] = {}
    reasons: list[str] = []
    triggers: list[str] = []
    atr = f.m5_atr or f.price * 0.003

    # トレンド・移動平均（20）
    t = 0.0
    a5, a25, a75 = f.m15_sma5, f.m15_sma25, f.m15_sma75
    if a5 is not None and a25 is not None:
        aligned_short = s * (a5 - a25) > 0
        aligned_full = aligned_short and a75 is not None and s * (a25 - a75) > 0
        if aligned_full:
            t += 8
            reasons.append(f"15分足の移動平均が{'上' if up else '下'}向きに並んでいます"
                           f"（SMA5 {_yen(a5)}・SMA25 {_yen(a25)}・SMA75 {_yen(a75)}）")
        elif aligned_short:
            t += 5 if a75 is not None else 6
        if s * (f.price - a25) > 0:
            t += 4
    if f.m15_sma25_slope is not None:
        t += _clip(s * f.m15_sma25_slope / 0.3 * 4, 4)
    if f.d_sma25 is not None and s * (f.price - f.d_sma25) > 0:
        t += 2
    if f.d_sma25 is not None and f.d_sma75 is not None and s * (f.d_sma25 - f.d_sma75) > 0:
        t += 2
    comp["trend"] = _clip(t, MAX["trend"])

    # VWAP（20）
    v = 0.0
    if f.vwap is not None:
        dist = s * (f.price - f.vwap) / atr
        if dist > 0:
            v += 10
            reasons.append(f"株価 {_yen(f.price)} が VWAP {_yen(f.vwap)} の{'上' if up else '下'}にあります")
            if dist <= 1.5:
                v += 6
            elif dist <= 3:
                v += 3
                reasons.append("VWAP からの乖離がやや大きく、伸び切りに注意が必要です")
        crossed = f.vwap_cross_up if up else f.vwap_cross_down
        if crossed:
            v += 4
            triggers.append("vwap_cross")
            reasons.append(f"直近の5分足で VWAP を{'上' if up else '下'}抜けました")
    comp["vwap"] = _clip(v, MAX["vwap"])

    # 出来高・売買代金（20）
    vo = 0.0
    r = f.m5_vol_ratio
    if r is not None:
        vo += 12 if r >= 3 else 10 if r >= 2 else 8 if r >= 1.5 else 6 if r >= 1.2 else 3 if r >= 1.0 else 0
        if r >= 1.5:
            reasons.append(f"5分足の出来高が平均の {r:.1f} 倍に増えています")
        if r >= 2.0:
            triggers.append("volume_surge")
    tv = f.turnover
    vo += 8 if tv >= 5e9 else 6 if tv >= 1e9 else 4 if tv >= 3e8 else 2 if tv >= 1e8 else 0
    comp["volume"] = _clip(vo, MAX["volume"])

    # RSI・MACD（15）
    m = 0.0
    if f.m5_rsi is not None:
        rv = f.m5_rsi if up else 100 - f.m5_rsi
        if 50 <= rv <= 70:
            m += 6
        elif 45 <= rv < 50:
            m += 3
        elif 70 < rv <= 78:
            m += 2
            reasons.append(f"RSI が {f.m5_rsi:.0f} で過熱気味です")
        elif rv > 78:
            reasons.append(f"RSI が {f.m5_rsi:.0f} で過熱しています")
        if f.m5_rsi_prev is not None and s * (f.m5_rsi - f.m5_rsi_prev) > 0:
            m += 2
    if f.m5_macd_hist is not None:
        if s * f.m5_macd_hist > 0:
            m += 4
            reasons.append(f"5分足の MACD が{'買い' if up else '売り'}方向です")
        if f.m5_macd_hist_prev is not None:
            if s * (f.m5_macd_hist - f.m5_macd_hist_prev) > 0:
                m += 3
            if s * f.m5_macd_hist_prev <= 0 < s * f.m5_macd_hist:
                triggers.append("momentum_change")
    comp["momentum"] = _clip(m, MAX["momentum"])

    # ブレイクアウト・押し目（15）
    p = 0.0
    hi_ref = max(x for x in (f.m5_recent_high, f.day_high_before) if x is not None) \
        if (f.m5_recent_high or f.day_high_before) else None
    lo_ref = min(x for x in (f.m5_recent_low, f.day_low_before) if x is not None) \
        if (f.m5_recent_low or f.day_low_before) else None
    breakout = (up and hi_ref is not None and f.price > hi_ref) or \
               (not up and lo_ref is not None and f.price < lo_ref)
    if breakout:
        p = 10 + (5 if (r or 0) >= 1.5 else 0)
        triggers.append("breakout")
        reasons.append(f"当日の{'高値' if up else '安値'} {_yen(hi_ref if up else lo_ref)} を"
                       f"{'上' if up else '下'}抜けました")
    else:
        trend_ok = a5 is not None and a25 is not None and s * (a5 - a25) > 0
        near_support = f.vwap is not None and abs(f.price - f.vwap) <= 0.6 * atr
        resuming = f.m1_momentum is not None and s * f.m1_momentum > 0
        if trend_ok and near_support and resuming:
            p = 12
            key = "pullback_buy" if up else "rally_sell"
            triggers.append(key)
            reasons.append(f"{'上昇' if up else '下落'}トレンド中に VWAP 付近まで"
                           f"{'押して反発' if up else '戻して反落'}しています")
    if a25 is not None and f.vwap is not None and "momentum_change" in triggers \
            and s * (f.price - a25) > 0 and ("vwap_cross" in triggers):
        triggers.append("trend_reversal")
    comp["pattern"] = _clip(p, MAX["pattern"])

    # 流動性・スプレッド（10）
    lq = 0.0
    at = f.avg_turnover_20d or 0
    lq += 6 if at >= 1e10 else 5 if at >= 3e9 else 4 if at >= 1e9 else 2 if at >= 3e8 else 0
    sp = f.spread_ticks
    lq += 2 if sp is None else 4 if sp <= 1 else 2 if sp <= 2 else 0
    comp["liquidity"] = _clip(lq, MAX["liquidity"])

    total = int(round(sum(comp.values())))
    return ScoreResult(direction, total, comp, reasons, triggers)


def evaluate_gates(f: Features, res: ScoreResult, settings: Settings, mode: Mode, rr_net: float | None) -> list[Gate]:
    up = res.direction == "buy"
    s = 1 if up else -1
    liquid = (f.avg_turnover_20d or 0) >= settings.min_avg_turnover_yen and \
        (f.spread_ticks is None or f.spread_ticks <= settings.max_spread_ticks)
    rr_ok = rr_net is not None and rr_net >= settings.min_rr
    gates: list[Gate] = []
    if not up:
        gates.append(Gate("shortable", "貸借銘柄（空売り可）", f.shortable))
    if mode == "cautious":
        trend_dir = f.m15_sma5 is not None and f.m15_sma25 is not None and s * (f.m15_sma5 - f.m15_sma25) > 0
        vw = f.vwap is not None and s * (f.price - f.vwap) > 0
        rsi_ok = f.m5_rsi is not None and (f.m5_rsi <= 70 if up else f.m5_rsi >= 30)
        gates += [
            Gate("vwap_trend", "VWAP とトレンドが一致", vw and trend_dir),
            Gate("volume", f"出来高の裏付け（{settings.min_volume_ratio_cautious:g}倍以上）",
                 (f.m5_vol_ratio or 0) >= settings.min_volume_ratio_cautious),
            Gate("ma_dir", "移動平均の向きが一致",
                 f.m15_sma25_slope is not None and s * f.m15_sma25_slope > 0),
            Gate("macd", "MACD が同じ方向", f.m5_macd_hist is not None and s * f.m5_macd_hist > 0),
            Gate("rsi", "RSI が過熱していない", rsi_ok),
        ]
    else:
        names = "・".join(TRIGGER_NAMES[t] for t in res.triggers) or "なし"
        gates.append(Gate("trigger", f"売買のきっかけ（{names}）", bool(res.triggers)))
    gates += [
        # 欠けのある足を正常な足として判定に使わない（約定のない分とデータの欠けは区別できないため安全側）
        Gate("data_gaps", "直近の5分足に欠けがない（1分足がそろっている）", f.m5_missing == 0),
        Gate("liquidity", "流動性が十分", liquid),
        Gate("rr", f"リスクリワード 1:{settings.min_rr:g} 以上", rr_ok),
    ]
    return gates


def label_for(total: int, gates: list[Gate], settings: Settings, mode: Mode) -> Label:
    if not all(g.passed for g in gates):
        return "様子見"
    strong, cand = settings.thresholds(mode)
    if total >= strong:
        return "強い候補"
    if total >= cand:
        return "候補"
    return "様子見"
