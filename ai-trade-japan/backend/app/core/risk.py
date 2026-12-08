"""資金管理：1日の最大損失・同時保有数・連敗による新規停止。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime

from app.core.settings_model import Settings


@dataclass
class TradeLite:
    opened_at: datetime
    closed_at: datetime | None
    pnl: float | None
    capital_used: float = 0.0


@dataclass
class RiskStatus:
    allow_new: bool
    reasons: list[str] = field(default_factory=list)
    daily_pnl: float = 0.0
    daily_loss_limit: float = 0.0
    remaining_loss_budget: float = 0.0
    open_positions: int = 0
    consecutive_losses: int = 0
    capital_in_use: float = 0.0
    capital_available: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def risk_status(trades: list[TradeLite], settings: Settings, today: date) -> RiskStatus:
    closed_today = sorted((t for t in trades if t.closed_at is not None and t.closed_at.date() == today),
                          key=lambda t: t.closed_at)
    daily_pnl = sum(t.pnl or 0 for t in closed_today)
    open_trades = [t for t in trades if t.closed_at is None]
    streak = 0
    for t in reversed(closed_today):
        if (t.pnl or 0) < 0:
            streak += 1
        else:
            break
    limit = settings.capital * settings.daily_max_loss_pct / 100
    in_use = sum(t.capital_used for t in open_trades)
    reasons = []
    if -daily_pnl >= limit:
        reasons.append(f"本日の損失が上限（{limit:,.0f}円）に達しました")
    if len(open_trades) >= settings.max_positions:
        reasons.append(f"同時保有が上限（{settings.max_positions}件）です")
    if streak >= settings.max_consecutive_losses:
        reasons.append(f"{streak}連敗したため本日の新規エントリーを停止しています")
    return RiskStatus(
        allow_new=not reasons, reasons=reasons, daily_pnl=daily_pnl, daily_loss_limit=limit,
        remaining_loss_budget=max(0.0, limit + daily_pnl), open_positions=len(open_trades),
        consecutive_losses=streak, capital_in_use=in_use,
        capital_available=max(0.0, settings.capital - in_use),
    )
