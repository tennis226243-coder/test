"""株価データ提供元の共通インターフェース。提供元はここを実装すれば差し替えられる。

提供元ごとに「何が取れるか（capabilities）」を宣言する。取れない時間足を別の時間足から作り出してはいけない
（例：日足しか取れない提供元で1分足を作らない）。1分足から5分足・15分足を集計するのは、
細かいデータから粗いデータを作るだけなので許可している（capabilities では "aggregated" と表す）。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Literal

from app.data.universe import StockInfo

# 画面に出すデータ状態
#   realtime: リアルタイム / delayed: 遅延 / daily: 日足のみ / sample: サンプル（検証専用）
#   stale: 古い / error: 取得エラー / none: 未取得
DataState = Literal["realtime", "delayed", "daily", "eod_minute", "sample", "stale", "error", "none"]
# 提供元が配信するデータの性質
Latency = Literal["realtime", "delayed", "eod", "sample"]
Support = Literal["native", "aggregated", "none"]


@dataclass(frozen=True)
class Bar:
    t: datetime  # 足の開始時刻（JST, aware）
    o: float
    h: float
    l: float
    c: float
    v: float
    va: float | None = None  # 売買代金（円）。提供元が出さない場合は None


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


@dataclass(frozen=True)
class Capabilities:
    """提供元が対応している機能。画面の「データ提供元」と、更新・判定の可否に使う。"""
    m1: Support
    m5: Support
    m15: Support
    daily: Support
    quote: bool  # 現在値（最良気配を含む場合あり）
    volume: bool
    vwap: bool  # VWAP 計算用の当日1分足（価格×出来高）が取れる
    intraday_today: bool  # ザラ場中に当日の分足を取得できる
    history_intraday: bool  # 過去の分足を取得できる（バックテスト用）
    latency: Latency
    delay_sec: int = 0  # delayed のときの遅延秒数
    min_refresh_interval_sec: int = 30  # 更新の最短間隔（利用条件・レート制限から決める）
    indices: tuple[str, ...] = ()
    notes: str = ""

    def roles(self) -> list[dict]:
        """この提供元のデータを何に使うか（データの種類ごと）。対象時刻の違うデータを混ぜないために明示する。"""
        out = []
        if self.latency == "sample":
            return [{"kind": "sample", "label": "サンプルデータ", "usage": "開発・画面テストのみ", "realtime_judgement": False}]
        if self.latency in ("realtime", "delayed") and self.intraday_today:
            out.append({"kind": self.latency, "label": "リアルタイム" if self.latency == "realtime" else "遅延データ",
                        "usage": "取引中の株価更新・AI候補選定", "realtime_judgement": True})
        if self.latency == "eod" and self.history_intraday:
            out.append({"kind": "eod_minute", "label": "日次更新の分足データ",
                        "usage": "過去分析・バックテスト・5分/15分足の集計・条件検証", "realtime_judgement": False})
        if self.daily != "none":
            out.append({"kind": "daily", "label": "日足データ", "usage": "日足分析・中長期トレンド",
                        "realtime_judgement": False})
        return out

    def to_dict(self) -> dict:
        d = asdict(self)
        d["indices"] = list(self.indices)
        d["roles"] = self.roles()
        return d


class ProviderError(RuntimeError):
    pass


class RateLimitError(ProviderError):
    """提供元の利用上限に達した。すぐに再試行してはいけない。"""


class NotYetUpdated(ProviderError):
    """提供元の更新予定時刻を過ぎても、その日のデータがまだ載っていない（未更新として扱う）。"""


class MarketDataProvider(ABC):
    name: str = "base"
    label: str = "基底"
    capabilities: Capabilities

    @property
    def is_sample(self) -> bool:
        return self.capabilities.latency == "sample"

    @abstractmethod
    def universe(self) -> list[StockInfo]:
        """銘柄検索・ウォッチリスト追加に使う銘柄一覧。"""

    def stock(self, code: str) -> StockInfo | None:
        return next((s for s in self.universe() if s.code == code), None)

    def target_codes(self) -> list[str]:
        """更新ボタンで取得する対象（既定は全銘柄）。"""
        return [s.code for s in self.universe()]

    @abstractmethod
    def intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        """d 日の1分足。now より後の足は含めない（先読み防止）。取得できない提供元は ProviderError。"""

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

    def prefetch(self, codes: list[str], start: date, end: date) -> None:  # noqa: B027
        """まとめて取得できる提供元はここで先に取得しておく（任意）。"""


@dataclass
class ProviderSnapshot:
    """1回の取得結果。status が error のとき bars は空。"""
    status: DataStatus
    bars: list[Bar] = field(default_factory=list)
