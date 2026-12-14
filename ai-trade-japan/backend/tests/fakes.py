"""テスト用の提供元（サンプルデータを壊す・遅らせる・日足だけにする）。"""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from app.data.providers.base import Bar, ProviderError, RateLimitError
from app.data.providers.sample import SampleProvider


class Fake(SampleProvider):
    def __init__(self, name: str = "fake", label: str = "テスト提供元", factor: float = 1.0,
                 broken: dict[str, str] | None = None, fail: set[str] | None = None,
                 rate_limit_after: int | None = None, **caps):
        super().__init__()
        self.name, self.label, self.factor = name, label, factor
        self.broken, self.fail = broken or {}, fail or set()
        self.capabilities = replace(SampleProvider.capabilities, **caps)
        self.calls = 0
        self.rate_limit_after = rate_limit_after

    def _tick(self, code: str) -> None:
        self.calls += 1
        if self.rate_limit_after is not None and self.calls > self.rate_limit_after:
            raise RateLimitError("テスト：利用上限")
        if code in self.fail:
            raise ProviderError("テスト：取得失敗")

    def _scale(self, bars: list[Bar]) -> list[Bar]:
        if self.factor == 1.0:
            return bars
        return [Bar(b.t, b.o * self.factor, b.h * self.factor, b.l * self.factor, b.c * self.factor, b.v)
                for b in bars]

    def intraday(self, code, d, now):
        self._tick(code)
        if not self.capabilities.intraday_today and not self.capabilities.history_intraday:
            raise ProviderError("このテスト提供元は分足を提供しません")
        bars = self._scale(super().intraday(code, d, now))
        kind = self.broken.get(code)
        if kind and bars:
            b = bars[-1]
            if kind == "high_below_low":
                bars[-1] = Bar(b.t, b.o, b.l - 1, b.h + 1, b.c, b.v)
            elif kind == "negative_volume":
                bars[-1] = Bar(b.t, b.o, b.h, b.l, b.c, -100)
            elif kind == "duplicate":
                bars.append(b)
            elif kind == "out_of_session":
                bars.append(Bar(b.t.replace(hour=16, minute=0), b.o, b.h, b.l, b.c, b.v))
            elif kind == "zero_price":
                bars[-1] = Bar(b.t, 0, b.h, 0, b.c, b.v)
            elif kind == "spike":
                bars[-1] = Bar(b.t, b.o, b.c * 3, b.l, b.c * 3, b.v)
            elif kind == "gaps":  # 約定のない分がある（実データに近い）
                bars = [x for i, x in enumerate(bars) if i % 7 != 3]
        return bars

    def daily(self, code, end, days):
        self._tick(code)
        return self._scale(super().daily(code, end, days))


def eod_provider(**kw) -> Fake:
    """日足だけの提供元（J-Quants の分足アドオンなしに相当）。"""
    return Fake("eod", "日足のみの提供元", latency="eod", intraday_today=False, history_intraday=False,
                m1="none", m5="none", m15="none", quote=False, vwap=False, min_refresh_interval_sec=3600,
                indices=(), **kw)


def eod_minute_provider(**kw) -> Fake:
    """日次更新の分足を出す提供元（J-Quants の分足アドオンありに相当。当日分は取れない）。"""
    return Fake("eodm", "日次更新の分足の提供元", latency="eod", intraday_today=False, history_intraday=True,
                m1="native", m5="aggregated", m15="aggregated", quote=False, vwap=False,
                min_refresh_interval_sec=3600, indices=(), **kw)


def shift(bars: list[Bar], minutes: int) -> list[Bar]:
    return [Bar(b.t + timedelta(minutes=minutes), b.o, b.h, b.l, b.c, b.v) for b in bars]
