"""日足だけで行う分析（日足しか取得できない提供元のとき）。当日のデイトレード判定は行わない。"""
from __future__ import annotations

import numpy as np

from app.core import indicators as ind
from app.data.providers.base import Bar


def _v(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return None if np.isnan(x) else round(x, 2)


def daily_summary(daily: list[Bar]) -> dict | None:
    if len(daily) < 2:
        return None
    a = ind.arrays(daily)
    c = a["c"]
    s5, s25, s75 = (_v(ind.last(ind.sma(c, n))) for n in (5, 25, 75))
    rsi = _v(ind.last(ind.rsi(c, 14)))
    atr = _v(ind.last(ind.atr(a["h"], a["l"], c, 14)))
    last, prev = daily[-1], daily[-2]
    if s5 and s25 and s75:
        trend = "上昇" if s5 > s25 > s75 else ("下降" if s5 < s25 < s75 else "横ばい・方向感なし")
    else:
        trend = "判定に必要な本数が足りません"
    turn = [b.c * b.v for b in daily[-20:]]
    return {
        "date": last.t.date().isoformat(), "close": last.c, "prev_close": prev.c,
        "change": round(last.c - prev.c, 2), "change_pct": round((last.c / prev.c - 1) * 100, 2),
        "volume": last.v, "sma5": s5, "sma25": s25, "sma75": s75, "rsi14": rsi, "atr14": atr,
        "avg_turnover_20d": round(float(np.mean(turn))) if turn else None, "trend": trend,
        "high_20d": max(b.h for b in daily[-20:]), "low_20d": min(b.l for b in daily[-20:]),
    }
