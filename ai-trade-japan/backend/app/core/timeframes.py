"""1分足から3/5/15/30分足を作る。前場（9:00〜）と後場（12:30〜）の開始にそろえる。"""
from __future__ import annotations

from datetime import time, timedelta

from app.data.providers.base import Bar

TIMEFRAMES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30}


def _bucket_start(b: Bar, minutes: int):
    t = b.t
    start = t.replace(hour=9, minute=0, second=0, microsecond=0)
    if t.time() >= time(12, 30):
        start = t.replace(hour=12, minute=30, second=0, microsecond=0)
    offset = int((t - start).total_seconds() // 60)
    return start + timedelta(minutes=(offset // minutes) * minutes)


def resample(bars: list[Bar], minutes: int, drop_incomplete: bool = False) -> list[Bar]:
    """1分足を minutes 分足にまとめる。drop_incomplete=True なら最後の未完成の足を除く。"""
    if minutes == 1:
        return list(bars)
    out: list[Bar] = []
    cur: list[Bar] = []
    key = None
    for b in bars:
        k = _bucket_start(b, minutes)
        if key is not None and k != key:
            out.append(_merge(key, cur))
            cur = []
        key = k
        cur.append(b)
    if cur:
        complete = len(cur) == minutes or (cur[-1].t.time() in (time(11, 29), time(15, 29)))
        if complete or not drop_incomplete:
            out.append(_merge(key, cur))
    return out


def _merge(t, bars: list[Bar]) -> Bar:
    return Bar(t, bars[0].o, max(b.h for b in bars), min(b.l for b in bars), bars[-1].c, sum(b.v for b in bars))
