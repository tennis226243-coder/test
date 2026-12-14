from datetime import datetime

from app.core.features import Features
from app.core.planner import make_plan, size_position
from app.core.risk import TradeLite, risk_status
from app.core.settings_model import Settings
from app.data.market import JST


def feat(**kw) -> Features:
    base = dict(code="7203", name="トヨタ自動車", market="プライム", shortable=True, topix100=True,
                as_of=datetime(2026, 12, 8, 10, 0, tzinfo=JST), price=3000.0, prev_close=2950.0, change=50,
                change_pct=1.69, volume=1e7, turnover=3e10, tick=0.5, spread_ticks=1, m15_sma5=2990,
                m15_sma25=2970, m15_sma75=2950, m15_sma25_slope=0.4, m5_close=3000, m5_rsi=60, m5_rsi_prev=55,
                m5_macd_hist=1.0, m5_macd_hist_prev=0.5, m5_atr=10.0, m5_vol_ratio=1.8, m5_bb_upper=3010,
                m5_bb_lower=2960, m5_recent_high=3001, m5_recent_low=2990, vwap=2985, vwap_cross_up=False,
                vwap_cross_down=False, day_high_before=3002, day_low_before=2950, m1_momentum=0.1,
                change_5min_pct=0.1, d_sma25=2900, d_sma75=2850, prev_high=2980, prev_low=2930,
                avg_turnover_20d=5e10)
    base.update(kw)
    return Features(**base)


def test_buy_plan_uses_swing_low_and_2r_target():
    p = make_plan(feat(), "buy", Settings())
    assert p.stop_loss == 2989.5  # 直近安値 2990 の1呼値下
    assert p.risk_per_share == 10.5
    assert p.take_profit == 3021  # 2R
    assert p.entry_low <= 3000 <= p.entry_high
    assert p.ok and p.rr_net and p.rr_net >= 1.5
    assert p.shares % 100 == 0 and p.shares > 0
    assert p.expected_loss <= 1_000_000 * 0.005 + 1  # 1回の最大損失（0.5%）以内
    assert any("当日高値" in n for n in p.notes)  # 0.5 ATR 以内の高値は注意として出す


def test_resistance_shrinks_target_and_rejects_low_rr():
    p = make_plan(feat(day_high_before=3008.0), "buy", Settings())
    assert p.take_profit == 3007 and not p.ok  # 3008 の手前（3000円超の呼値は1円）
    assert any("リスクリワード" in x for x in p.problems)


def test_sell_plan_mirrors():
    p = make_plan(feat(m5_recent_high=3010, price=3000.0), "sell", Settings())
    assert p.stop_loss > 3000 > p.take_profit
    assert p.direction == "sell"


def test_stop_distance_clamped_to_atr():
    p = make_plan(feat(m5_recent_low=2900.0), "buy", Settings())
    assert p.risk_per_share <= 15.0 + 0.5  # 1.5 ATR 以内
    assert "ATR" in p.sl_basis


def test_position_sizing_lot_and_capital():
    s = Settings(capital=1_000_000)
    assert size_position(1000, 10, 0.5, s) == 400  # 5000 / 11 = 454 → 400
    assert size_position(3000, 10, 0.5, s) == 300  # 資金100万円で買えるのは300株まで
    assert size_position(58000, 10, 10, s) == 0  # 100株で資金超過
    assert size_position(3000, 10, 0.5, s, capital_available=500_000) == 100


def test_risk_limits():
    s = Settings()
    d = datetime(2026, 12, 8, 10, tzinfo=JST)
    losses = [TradeLite(d, d.replace(hour=10 + i), -1000) for i in range(3)]
    st = risk_status(losses, s, d.date())
    assert not st.allow_new and st.consecutive_losses == 3
    big = [TradeLite(d, d, -15000)]
    assert not risk_status(big, s, d.date()).allow_new
    opens = [TradeLite(d, None, None, 100000) for _ in range(3)]
    st = risk_status(opens, s, d.date())
    assert not st.allow_new and st.capital_available == 700000
    win_after = losses + [TradeLite(d, d.replace(hour=14), 500)]
    assert risk_status(win_after, s, d.date()).allow_new


def test_settings_validation():
    import pytest
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Settings(cautious_candidate=90, cautious_strong=85)
    with pytest.raises(ValidationError):
        Settings(max_loss_per_trade_pct=2, daily_max_loss_pct=1.5)
