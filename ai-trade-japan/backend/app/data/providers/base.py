"""株価データ提供元の共通インターフェース。提供元はここを実装すれば差し替えられる。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

from app.data.universe import StockInfo

DataState = Literal["realtime", "delayed", "sample", "error"]


@dataclass(frozen=True)
class Bar:
    t: datetime  # 足の開始時刻（JST, aware）
    o: float
    h: float
    l: float
    c: float
    v: float


@dataclass
class DataStatus:
    state: DataState
    as_of: datetime | None  # 最後に取得できたデータの時刻
    provider: str
    message: str = ""


@dataclass
class Quote:
    code: str
    price: float
    prev_close: float
    bid: float | None
    ask: float | None
    as_of: datetime


@dataclass
class ProviderSnapshot:
    """1回の取得結果。status が error のとき bars は空。"""
    status: DataStatus
    bars: list[Bar] = field(default_factory=list)


class ProviderError(RuntimeError):
    pass


class MarketDataProvider(ABC):
    name: str = "base"

    @abstractmethod
    def universe(self) -> list[StockInfo]: ...

    def stock(self, code: str) -> StockInfo | None:
        return next((s for s in self.universe() if s.code == code), None)

    @abstractmethod
    def intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        """d 日の1分足。now より後の足は含めない（先読み防止）。"""

    @abstractmethod
    def daily(self, code: str, end: date, days: int) -> list[Bar]:
        """end を含む直近 days 営業日の日足（古い順）。"""

    @abstractmethod
    def index_intraday(self, code: str, d: date, now: datetime) -> list[Bar]: ...

    @abstractmethod
    def index_daily(self, code: str, end: date, days: int) -> list[Bar]: ...

    @abstractmethod
    def quote(self, code: str, now: datetime) -> Quote: ...

    @abstractmethod
    def status(self, now: datetime) -> DataStatus: ...
