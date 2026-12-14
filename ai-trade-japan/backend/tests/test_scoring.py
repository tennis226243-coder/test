from app.core.scoring import evaluate_gates, label_for, score
from app.core.screening import analyze
from app.core.settings_model import Settings
from tests.test_planner_risk import feat


def test_score_bounds_and_components():
    s = Settings()
    r = score(feat(), "buy", s)
    assert 0 <= r.total <= 100
    assert set(r.components) == {"trend", "vwap", "volume", "momentum", "pattern", "liquidity"}
    assert r.components["trend"] <= 20 and r.components["liquidity"] <= 10
    assert r.reasons  # 根拠の文章がある
    assert score(feat(), "sell", s).total < r.total  # 上昇の材料なので売りは低い


def test_breakout_trigger():
    r = score(feat(price=3010.0, m5_recent_high=3005, day_high_before=3006), "buy", Settings())
    assert "breakout" in r.triggers


def test_cautious_gates_fail_when_rsi_overheated():
    s = Settings()
    f = feat(m5_rsi=80)
    r = score(f, "buy", s)
    gates = evaluate_gates(f, r, s, "cautious", 2.0)
    assert not next(g for g in gates if g.key == "rsi").passed
    assert label_for(99, gates, s, "cautious") == "様子見"


def test_label_thresholds_by_mode():
    s = Settings()
    assert label_for(85, [], s, "cautious") == "強い候補"
    assert label_for(80, [], s, "cautious") == "候補"
    assert label_for(74, [], s, "cautious") == "様子見"
    assert label_for(80, [], s, "aggressive") == "強い候補"
    assert label_for(65, [], s, "aggressive") == "候補"
    assert label_for(64, [], s, "aggressive") == "様子見"


def test_short_requires_shortable():
    s = Settings()
    a = analyze(feat(shortable=False, price=2900.0, vwap=2990, m15_sma5=2950, m15_sma25=2980,
                     m15_sma75=3000, m15_sma25_slope=-0.5, m5_macd_hist=-1, m5_macd_hist_prev=-0.5,
                     m5_rsi=40, m5_recent_high=2910, m5_recent_low=2895), s, "aggressive")
    assert a.best.direction == "buy"  # 空売り不可の銘柄は売り候補にしない


def test_risk_block_forces_watch():
    from app.core.risk import RiskStatus
    rs = RiskStatus(allow_new=False, reasons=["3連敗したため本日の新規エントリーを停止しています"],
                    capital_available=1e6)
    a = analyze(feat(), Settings(), "aggressive", rs)
    assert a.label == "様子見" and a.blocked_by_risk
