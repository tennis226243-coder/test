from datetime import date, datetime, timedelta

import numpy as np

from app.core import indicators as ind
from app.core.timeframes import resample
from app.data.market import JST, session_minutes
from app.data.providers.base import Bar


def test_sma_ema():
    x = np.arange(1, 11, dtype=float)
    s = ind.sma(x, 5)
    assert np.isnan(s[3]) and s[4] == 3 and s[-1] == 8
    e = ind.ema(x, 3)
    assert e[2] == 2 and abs(e[3] - 3) < 1e-9


def test_rsi_extremes_and_known_value():
    up = np.arange(1, 30, dtype=float)
    assert ind.rsi(up)[-1] == 100
    down = up[::-1].copy()
    assert ind.rsi(down)[-1] == 0
    c = np.array([44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03,
                  45.61, 46.28, 46.28])
    assert abs(ind.rsi(c)[14] - 70.53) < 0.1  # Wilder の例


def test_macd_bollinger_atr_vwap():
    c = np.linspace(100, 130, 60)
    line, sig, hist = ind.macd(c)
    assert line[-1] > 0 and not np.isnan(sig[-1])
    u, m, l = ind.bollinger(c)
    assert u[-1] > m[-1] > l[-1]
    assert ind.bollinger_last(c) == (u[-1], l[-1]) or abs(ind.bollinger_last(c)[0] - u[-1]) < 1e-9
    h, lo = c + 1, c - 1
    assert abs(ind.atr(h, lo, c)[-1] - 2.0) < 0.6
    v = np.array([100, 300.0])
    vw = ind.vwap(np.array([10, 20.0]), np.array([10, 20.0]), np.array([10, 20.0]), v)
    assert vw[-1] == (10 * 100 + 20 * 300) / 400


def test_resample_aligns_to_sessions():
    d = date(2026, 12, 8)
    bars = [Bar(t, 1, 2, 0.5, 1.5, 10) for t in session_minutes(d)]
    m5 = resample(bars, 5)
    assert len(m5) == 66 and m5[0].v == 50
    assert m5[30].t == datetime(2026, 12, 8, 12, 30, tzinfo=JST)  # 後場の最初の足
    m15 = resample(bars, 15)
    assert len(m15) == 22
    partial = resample(bars[:7], 5, drop_incomplete=True)
    assert len(partial) == 1 and partial[0].t == bars[0].t
    assert resample(bars[:7], 5)[-1].t == bars[0].t + timedelta(minutes=5)
