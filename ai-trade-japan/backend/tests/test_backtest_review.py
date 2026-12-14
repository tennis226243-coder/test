from datetime import date, datetime, time

from app.core.backtest import metrics, run_backtest
from app.core.review import ClosedTrade, propose, review_stats, template_narrative
from app.core.settings_model import Settings
from app.data.market import JST
from app.data.providers.base import Bar
from app.data.providers.sample import SampleProvider

DAY = date(2026, 12, 8)
CUT = datetime.combine(DAY, time(12, 30), JST)


class FutureChanged(SampleProvider):
    """12:30 以降の値動きだけを大きく変えたデータ。判定が未来を見ていなければ、それ以前の取引は変わらない。"""

    def intraday(self, code, d, now):
        bars = super().intraday(code, d, now)
        if d != DAY:
            return bars
        return [b if b.t < CUT else Bar(b.t, b.o * 1.2, b.h * 1.25, b.l * 1.15, b.c * 1.2, b.v * 5) for b in bars]


def test_no_lookahead():
    s = Settings()
    a = run_backtest(SampleProvider(), s, "aggressive", DAY, 1)
    b = run_backtest(FutureChanged(), s, "aggressive", DAY, 1)
    before_a = [(t.code, t.entry_time, t.entry, t.direction) for t in a.trades if t.entry_time < "12:30"]
    before_b = [(t.code, t.entry_time, t.entry, t.direction) for t in b.trades if t.entry_time < "12:30"]
    assert before_a  # 比較する取引が実際にあること
    assert before_a == before_b


def test_backtest_respects_risk_and_costs():
    s = Settings(max_positions=1)
    r = run_backtest(SampleProvider(), s, "aggressive", DAY, 2)
    by_day = {}
    for t in r.trades:
        by_day.setdefault(t.day, []).append(t)
        assert t.shares % 100 == 0
        assert t.reason in ("take_profit", "stop_loss", "close")
    for trades in by_day.values():  # 同時保有1件：前の取引の決済後にしか次が始まらない
        trades.sort(key=lambda t: t.entry_time)
        for x, y in zip(trades, trades[1:]):
            assert y.entry_time >= x.exit_time
    assert r.metrics.trades == len(r.trades)


def test_metrics():
    m = metrics([100, -50, 200, -50, -50])
    assert m.trades == 5 and m.wins == 2 and m.win_rate == 40.0
    assert m.total_pnl == 150 and m.profit_factor == 2.0
    assert m.max_drawdown == 100 and m.max_loss_streak == 2 and m.expectancy == 30
    assert metrics([]).trades == 0


def _t(pnl, mode="aggressive", reason="stop_loss", trig=("breakout",)):
    return ClosedTrade("buy", mode, pnl, reason, 10, 10, list(trig), 100, 99, 101, 70)


def test_review_stats_and_proposals():
    trades = [_t(-100) for _ in range(5)] + [_t(300, reason="take_profit")]
    st = review_stats(trades)
    assert st["n"] == 6 and st["by_mode"]["aggressive"]["win_rate"] < 40
    assert st["entry_accuracy"] == 100.0
    ps = propose(st, Settings())
    keys = {p.key for p in ps}
    assert "aggressive_candidate" in keys and "min_rr" in keys
    assert next(p for p in ps if p.key == "aggressive_candidate").proposed_value == 70
    assert "勝率" in template_narrative(st)


def test_review_no_proposal_with_few_trades():
    st = review_stats([_t(-100) for _ in range(3)])
    assert propose(st, Settings()) == []
    assert "提案は行いません" in template_narrative(st)
