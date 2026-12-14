"""利用者が変更できる設定。値の範囲は pydantic で検証する。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Mode = Literal["cautious", "aggressive"]


class NotifySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_candidate: bool = True
    entry_ready: bool = True
    take_profit: bool = True
    stop_loss: bool = True
    volume_surge: bool = True
    price_spike: bool = True
    signal_invalidated: bool = True


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Mode = "cautious"
    capital: float = Field(1_000_000, ge=100_000, le=10_000_000_000)
    max_loss_per_trade_pct: float = Field(0.5, gt=0, le=5)
    daily_max_loss_pct: float = Field(1.5, gt=0, le=10)
    max_positions: int = Field(3, ge=1, le=10)
    max_consecutive_losses: int = Field(3, ge=1, le=10)
    min_rr: float = Field(1.5, ge=1.0, le=5)
    fee_per_order_yen: float = Field(0, ge=0, le=10_000)  # 片道の定額手数料
    fee_rate_pct: float = Field(0.0, ge=0, le=1)  # 片道の約定代金に対する率
    slippage_ticks: int = Field(1, ge=0, le=10)  # 片道
    min_avg_turnover_yen: float = Field(300_000_000, ge=0)  # 20日平均売買代金の下限
    max_spread_ticks: float = Field(3, ge=1, le=20)
    cautious_strong: int = Field(85, ge=50, le=100)
    cautious_candidate: int = Field(75, ge=40, le=100)
    aggressive_strong: int = Field(80, ge=50, le=100)
    aggressive_candidate: int = Field(65, ge=40, le=100)
    min_volume_ratio_cautious: float = Field(1.2, ge=0.5, le=10)
    volume_surge_ratio: float = Field(3.0, ge=1.5, le=20)
    spike_pct: float = Field(3.0, ge=0.5, le=20)
    max_candidates: int = Field(10, ge=1, le=10)
    # 株価データの更新：0=手動のみ。自動更新はデータ提供元が許す間隔以上に限る（API で検証）
    refresh_interval_sec: Literal[0, 30, 60, 300] = 0
    # 遅延データの扱い：reference=遅延と明示して参考表示 / exclude=候補に出さない
    delayed_policy: Literal["reference", "exclude"] = "reference"
    # データ提供元の優先順位（空なら環境変数 DATA_SOURCES の順）
    source_priority: list[str] = Field(default_factory=list, max_length=10)
    # 複数の提供元を照合するとき、警告を出す終値の差（%）
    crosscheck_tolerance_pct: float = Field(0.5, gt=0, le=10)
    notify: NotifySettings = NotifySettings()

    @model_validator(mode="after")
    def _check(self) -> "Settings":
        if self.cautious_candidate > self.cautious_strong:
            raise ValueError("慎重モードの「候補」の点数は「強い候補」以下にしてください")
        if self.aggressive_candidate > self.aggressive_strong:
            raise ValueError("積極モードの「候補」の点数は「強い候補」以下にしてください")
        if self.max_loss_per_trade_pct > self.daily_max_loss_pct:
            raise ValueError("1回の最大損失は1日の最大損失以下にしてください")
        return self

    def thresholds(self, mode: Mode | None = None) -> tuple[int, int]:
        m = mode or self.mode
        if m == "cautious":
            return self.cautious_strong, self.cautious_candidate
        return self.aggressive_strong, self.aggressive_candidate


# 反省会の提案で変更してよい項目（承認時のみ変更される）
TUNABLE_KEYS = {
    "cautious_strong", "cautious_candidate", "aggressive_strong", "aggressive_candidate",
    "min_volume_ratio_cautious", "min_rr", "max_loss_per_trade_pct", "slippage_ticks",
}
