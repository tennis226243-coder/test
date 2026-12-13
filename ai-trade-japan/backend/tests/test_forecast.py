"""株価の予想レンジ（統計的な目安）。"""
import math
from datetime import datetime, timedelta

import numpy as np
from fastapi.testclient import TestClient

from app.core.forecast import MIN_RETURNS, calibrate, clean_returns, forecast, future_times
from app.core.timeframes import AggBar
from app.data.market import JST
from app.main import create_app
from tests.conftest import make_ctx
from tests.fakes import eod_minute_provider


def bars5(prices, start=datetime(2026, 12, 8, 9, 0, tzinfo=JST), missing_at=()):
    out, t = [], start
    for i, p in enumerate(prices):
        if datetime.combine(t.date(), datetime.min.time(), JST).replace(hour=11, minute=30) <= t < \
                datetime.combine(t.date(), datetime.min.time(), JST).replace(hour=12, minute=30):
            t = t.replace(hour=12, minute=30)
        out.append(AggBar(t, p, p * 1.001, p * 0.999, p, 1000.0, None, 1 if i in missing_at else 0, True))
        t += timedelta(minutes=5)
    return out


def walk(n, seed=1, sigma=0.002, p0=1000.0):
    rng = np.random.default_rng(seed)
    return list(p0 * np.exp(np.cumsum(rng.normal(0, sigma, n))))


def test_future_times_skip_lunch_and_stop_before_close():
    t = future_times(datetime(2026, 12, 8, 11, 20, tzinfo=JST), 4)
    assert [x.strftime("%H:%M") for x in t] == ["11:25", "12:30", "12:35", "12:40"]
    t = future_times(datetime(2026, 12, 8, 15, 10, tzinfo=JST), 6)
    assert [x.strftime("%H:%M") for x in t] == ["15:15", "15:20"]  # 大引けの板寄せは予想しない


def test_returns_skip_gaps_lunch_and_missing_bars():
    b = bars5([100, 101, 102, 103], start=datetime(2026, 12, 8, 11, 15, tzinfo=JST))  # 11:15,11:20,11:25,12:30
    assert len(clean_returns(b)) == 2  # 昼休みをまたぐ値動きは使わない
    b = bars5([100, 101, 102, 103], missing_at=(2,))
    assert len(clean_returns(b)) == 1  # 欠けのある足の前後は使わない


def test_band_widens_with_horizon_and_center_is_bounded():
    f = forecast(bars5(walk(40)), steps=6)
    assert f is not None and len(f.points) == 6
    widths = [p.hi68 - p.lo68 for p in f.points]
    assert all(a < b for a, b in zip(widths, widths[1:]))
    assert math.isclose(widths[3] / widths[0], 2.0, rel_tol=0.05)  # √4 = 2
    for p in f.points:
        assert p.lo95 <= p.lo68 <= p.center <= p.hi68 <= p.hi95
        assert abs(math.log(p.center / f.base_price)) <= 0.5 * f.sigma * 5  # 向きは控えめ
    assert f.base_time == f.points[0].t  # 起点は最後の確定足の終わり


def test_not_enough_data_gives_no_forecast():
    assert forecast(bars5(walk(MIN_RETURNS - 5)), steps=6) is None
    unconfirmed = [AggBar(b.t, b.o, b.h, b.l, b.c, b.v, None, 0, False) for b in bars5(walk(60))]
    assert forecast(unconfirmed) is None  # 未確定の足は使わない


def test_calibration_is_walk_forward_and_close_to_stated_levels():
    # 本当にランダムウォークなら、68%・95% の範囲に入る割合はおおむねその値になる
    prices = walk(66 * 5, seed=7)
    days = []
    for d in range(5):
        start = datetime(2026, 12, 1 + d, 9, 0, tzinfo=JST)
        days += bars5(prices[d * 66:(d + 1) * 66], start=start)
    cal, errors = calibrate(days, 6)
    assert cal.samples > 150 and len(errors) == cal.samples
    assert 55 <= cal.within68 / cal.samples * 100 <= 85
    assert 85 <= cal.within95 / cal.samples * 100 <= 100
    assert 30 <= cal.direction_hit / max(1, cal.direction_samples) * 100 <= 70  # 向きはほぼ当たらない


def test_forecast_api(tmp_path):
    ctx = make_ctx(tmp_path, fixed_now="2026-12-08T10:45:00+09:00")
    with TestClient(create_app(ctx)) as c:
        r = c.get("/api/stocks/7203/forecast?steps=6").json()
        assert r["available"] is True and r["sample"] is True
        assert len(r["points"]) == 6 and r["points"][0]["time"].startswith("2026-12-08T10:45")
        assert r["history"] and r["history"][-1]["time"] < r["points"][0]["time"]
        assert r["calibration"]["samples"] > 0 and "保証" in r["disclaimer"]
        assert c.get("/api/stocks/7203/forecast?steps=99").status_code == 422
        assert c.get("/api/stocks/0000/forecast").status_code == 404


def test_forecast_refused_when_data_not_fresh_or_closed(tmp_path):
    from app.services.context import AppContext
    ctx = make_ctx(tmp_path, fixed_now="2026-12-08T10:45:00+09:00")
    later = AppContext(ctx.cfg.__class__(**{**ctx.cfg.__dict__, "fixed_now": "2026-12-08T11:00:00+09:00"}),
                       ctx.db, ctx.sources)
    with TestClient(create_app(later)) as c:
        r = c.get("/api/stocks/7203/forecast").json()
        assert r["available"] is False and "古い" in r["reason"]
    closed = AppContext(ctx.cfg.__class__(**{**ctx.cfg.__dict__, "fixed_now": "2026-12-08T16:00:00+09:00"}),
                        ctx.db, ctx.sources)
    with TestClient(create_app(closed)) as c:
        r = c.get("/api/stocks/7203/forecast").json()
        assert r["available"] is False


def test_forecast_refused_for_daily_update_minute_data(tmp_path):
    ctx = make_ctx(tmp_path / "eod", sources=[eod_minute_provider()], fixed_now="2026-12-08T10:45:00+09:00")
    with TestClient(create_app(ctx)) as c:
        r = c.get("/api/stocks/7203/forecast").json()
        assert r["available"] is False and "日次更新" in r["reason"]
