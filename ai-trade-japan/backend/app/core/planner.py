"""売買計画（エントリー範囲・利確・損切・株数・必要資金・想定損益・R:R）。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from math import floor

from app.core.features import Features
from app.core.scoring import Direction
from app.core.settings_model import Settings
from app.data.market import round_to_tick, tick_size

LOT = 100


@dataclass
class Plan:
    direction: Direction
    entry: float
    entry_low: float
    entry_high: float
    stop_loss: float
    take_profit: float
    risk_per_share: float
    reward_per_share: float
    rr_gross: float
    rr_net: float | None
    shares: int
    capital_needed: float
    expected_profit: float
    expected_loss: float
    costs: float
    tp_basis: str
    sl_basis: str
    ok: bool
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _fees(price: float, shares: int, s: Settings) -> float:
    """往復の手数料。"""
    return 2 * (s.fee_per_order_yen + price * shares * s.fee_rate_pct / 100)


def size_position(entry: float, risk_per_share: float, slip: float, settings: Settings,
                  capital_available: float | None = None) -> int:
    """1回の最大損失に収まる株数（100株単位）。"""
    budget = settings.capital * settings.max_loss_per_trade_pct / 100
    cap = settings.capital if capital_available is None else capital_available
    per_share = risk_per_share + 2 * slip + 2 * entry * settings.fee_rate_pct / 100
    if per_share <= 0:
        return 0
    shares = floor((budget - 2 * settings.fee_per_order_yen) / per_share / LOT) * LOT
    shares = min(shares, floor(cap / entry / LOT) * LOT)
    return max(0, shares)


def make_plan(f: Features, direction: Direction, settings: Settings,
              capital_available: float | None = None) -> Plan:
    up = direction == "buy"
    s = 1 if up else -1
    price = f.price
    tick = tick_size(price, f.topix100)
    atr = f.m5_atr if f.m5_atr and f.m5_atr > 0 else price * 0.003
    problems: list[str] = []
    notes: list[str] = []

    entry_low = round_to_tick(price - 0.1 * atr, f.topix100, "down")
    entry_high = round_to_tick(price + 0.1 * atr, f.topix100, "up")
    if entry_low >= price:
        entry_low = price - tick
    if entry_high <= price:
        entry_high = price + tick
    entry = price

    # 損切：直近の安値（売りは高値）の1呼値外。0.5〜1.5 ATR に収める
    swing = f.m5_recent_low if up else f.m5_recent_high
    if swing is not None and s * (entry - swing) > 0:
        raw = abs(entry - (swing - s * tick))
        sl_basis = f"直近の{'安値' if up else '高値'} {swing:,.1f} の1呼値外"
    else:
        raw = atr
        sl_basis = "ATR（5分足）の1倍"
    dist = min(max(raw, 0.5 * atr), 1.5 * atr)
    if dist != raw:
        sl_basis += "（ATR の範囲に調整）"
    stop = round_to_tick(entry - s * dist, f.topix100, "down" if up else "up")
    if s * (entry - stop) <= 0:
        stop = entry - s * tick
    risk = abs(entry - stop)

    # 利確：リスク幅の2倍。手前に抵抗線（売りは支持線）があればその手前
    target = entry + s * 2 * risk
    tp_basis = "リスク幅の2倍"
    # 0.5 ATR 以内の水準は「いま試している水準」とみなし、抜けることを前提に次の水準を見る
    levels = []
    pairs = (("当日高値", f.day_high_before), ("前日高値", f.prev_high)) if up else \
        (("当日安値", f.day_low_before), ("前日安値", f.prev_low))
    for name, lv in pairs:
        if lv is None or s * (lv - entry) <= 0:
            continue
        if abs(lv - entry) < 0.5 * atr:
            notes.append(f"{name} {lv:,.1f} に接近しています。{'上' if up else '下'}抜けを確認してからのエントリーが前提です")
            continue
        levels.append((lv, name))
    near = (min(levels) if up else max(levels)) if levels else None
    if near is not None and s * (near[0] - target) < 0:
        target = near[0] - s * tick
        tp_basis = f"{near[1]} {near[0]:,.1f} の手前"
    tp = round_to_tick(target, f.topix100, "down" if up else "up")
    reward = s * (tp - entry)

    slip = settings.slippage_ticks * tick
    shares = size_position(entry, risk, slip, settings, capital_available)
    costs = shares * 2 * slip + _fees(entry, shares, settings)
    rr_gross = reward / risk if risk > 0 else 0.0
    rr_net = None
    if risk > 0 and reward > 0:
        rr_net = (reward - 2 * slip) / (risk + 2 * slip)

    if reward <= 0:
        problems.append("利確の余地がありません")
    elif rr_net is None or rr_net < settings.min_rr:
        problems.append(f"コスト込みのリスクリワードが 1:{rr_net or 0:.2f} で、1:{settings.min_rr:g} に届きません")
    if shares < LOT:
        problems.append("資金と1回の最大損失の設定では100株を確保できません")

    return Plan(
        direction=direction, entry=entry, entry_low=entry_low, entry_high=entry_high,
        stop_loss=stop, take_profit=tp, risk_per_share=risk, reward_per_share=reward,
        rr_gross=round(rr_gross, 2), rr_net=round(rr_net, 2) if rr_net is not None else None,
        shares=shares, capital_needed=entry * shares,
        expected_profit=round(shares * (reward - 2 * slip) - _fees(entry, shares, settings), 0) if shares else 0.0,
        expected_loss=round(shares * (risk + 2 * slip) + _fees(entry, shares, settings), 0) if shares else 0.0,
        costs=round(costs, 0), tp_basis=tp_basis, sl_basis=sl_basis, ok=not problems, problems=problems, notes=notes,
    )
