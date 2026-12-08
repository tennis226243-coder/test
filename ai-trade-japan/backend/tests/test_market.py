from datetime import date, datetime

import numpy as np
import pytest

from app.data.market import (
    JST, is_trading_day, latest_session_date, market_phase, round_array_to_tick, round_to_tick,
    session_minutes, tick_size,
)


@pytest.mark.parametrize("price,topix100,tick", [
    (2999, False, 1), (3000, False, 1), (3001, False, 5), (30001, False, 50), (999, True, 0.1),
    (2999, True, 0.5), (9999, True, 1), (10001, True, 5),
])
def test_tick_size(price, topix100, tick):
    assert tick_size(price, topix100) == tick


def test_round_to_tick_modes():
    assert round_to_tick(3002.4, False, "nearest") == 3000
    assert round_to_tick(3002.6, False, "nearest") == 3005
    assert round_to_tick(3004.9, False, "down") == 3000
    assert round_to_tick(3000.1, False, "up") == 3005
    assert round_to_tick(152.34, True) == 152.3
    np.testing.assert_allclose(round_array_to_tick(np.array([3002.4, 152.34]), False), [3000, 152])


def test_calendar_and_phase():
    assert not is_trading_day(date(2026, 12, 6))  # 日曜
    assert not is_trading_day(date(2027, 1, 1))
    assert not is_trading_day(date(2026, 11, 23))  # 勤労感謝の日
    assert is_trading_day(date(2026, 12, 8))
    assert len(session_minutes(date(2026, 12, 8))) == 330
    assert market_phase(datetime(2026, 12, 8, 8, 59, tzinfo=JST)) == "pre"
    assert market_phase(datetime(2026, 12, 8, 11, 45, tzinfo=JST)) == "lunch"
    assert market_phase(datetime(2026, 12, 8, 15, 29, tzinfo=JST)) == "open"
    assert market_phase(datetime(2026, 12, 8, 15, 30, tzinfo=JST)) == "closed"
    assert latest_session_date(datetime(2026, 12, 8, 8, 0, tzinfo=JST)) == date(2026, 12, 7)
    assert latest_session_date(datetime(2026, 12, 6, 12, 0, tzinfo=JST)) == date(2026, 12, 4)
