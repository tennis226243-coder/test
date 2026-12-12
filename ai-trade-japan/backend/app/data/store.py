"""「株価データ更新」で取得・検査済みのデータを保持する場所。

画面・AI銘柄選定はここ（StoreProvider）だけを読む。提供元に直接は問い合わせない。
更新に失敗した銘柄は、前回のデータを残したうえで status="error" とし、現在値として扱わない。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from app.data.market import JST, latest_session_date, previous_trading_day
from app.data.providers.base import Bar, DataStatus, MarketDataProvider, ProviderError, Quote
from app.data.quality import Issue, data_end, expected_daily_date, freshness
from app.data.universe import StockInfo

StockStatus = Literal["ok", "invalid", "error", "insufficient"]


@dataclass
class StockData:
    info: StockInfo
    source: str  # 採用した提供元
    source_label: str
    kind: str  # realtime / delayed / daily / eod_minute（日次更新の分足） / sample
    delay_sec: int
    fetched_at: datetime  # 取得した時刻
    status: StockStatus
    daily: list[Bar] = field(default_factory=list)
    intraday: dict[date, list[Bar]] = field(default_factory=dict)
    bid: float | None = None
    ask: float | None = None
    issues: list[Issue] = field(default_factory=list)
    error: str | None = None
    from_previous: bool = False  # 今回の更新に失敗し、前回のデータを残している
    sources_tried: list[dict] = field(default_factory=list)

    def last_intraday(self, session: date) -> list[Bar]:
        return self.intraday.get(session, [])

    def daily_target_date(self, now: datetime) -> date | None:
        """日足の対象日（最新の日足の日付）。取得日時とは別に扱う。"""
        days = [b.t.astimezone(JST).date() for b in self.daily if b.t.date() <= now.date()]
        return max(days) if days else None

    def minute_target_date(self, now: datetime) -> date | None:
        """分足の対象日（分足がある最新の日付）。"""
        days = [d for d, bars in self.intraday.items() if bars and d <= now.date()]
        return max(days) if days else None

    def as_of(self, now: datetime) -> datetime | None:
        session = latest_session_date(now)
        today = [b for b in self.last_intraday(session) if b.t + timedelta(minutes=1) <= now]
        daily = [b for b in self.daily if b.t.date() <= now.date()]
        return data_end(daily, today)


@dataclass
class IndexData:
    code: str
    source: str
    kind: str
    fetched_at: datetime
    daily: list[Bar] = field(default_factory=list)
    intraday: dict[date, list[Bar]] = field(default_factory=dict)
    error: str | None = None


@dataclass
class StockQuality:
    """銘柄ごとのデータ状態（画面と判定の可否に使う）。"""
    state: str  # realtime / delayed / daily / eod_minute / sample / stale / error / invalid / insufficient / none
    kind: str | None
    source: str | None
    source_label: str | None
    fetched_at: datetime | None
    as_of: datetime | None
    from_previous: bool
    issues: list[Issue]
    message: str
    daily_target_date: date | None = None  # 日足の対象日
    minute_target_date: date | None = None  # 分足の対象日
    expected_date: date | None = None  # 日次更新データで、提供元が更新済みのはずの日付

    @property
    def usable_for_intraday(self) -> bool:
        return self.state in INTRADAY_STATES

    @property
    def realtime_judgement(self) -> bool:
        """取引中のリアルタイム判定に使えるか（日次更新・日足・サンプルは不可）。"""
        return self.state in ("realtime", "delayed")

    def to_dict(self) -> dict:
        return {
            "state": self.state, "kind": self.kind, "source": self.source, "source_label": self.source_label,
            "fetched_at": self.fetched_at.isoformat() if self.fetched_at else None,
            "as_of": self.as_of.isoformat() if self.as_of else None, "from_previous": self.from_previous,
            "issues": [i.to_dict() for i in self.issues], "message": self.message,
            "kind_label": KIND_LABELS.get(self.kind or "", None),
            "daily_target_date": self.daily_target_date.isoformat() if self.daily_target_date else None,
            "minute_target_date": self.minute_target_date.isoformat() if self.minute_target_date else None,
            "expected_date": self.expected_date.isoformat() if self.expected_date else None,
            "usage": USAGE.get(self.kind or "", None),
            "realtime_judgement": self.realtime_judgement,
        }


# 当日の分足判定に使ってよい状態（サンプルは検証用。実際の投資判断には使えない旨を画面に出す）
INTRADAY_STATES = ("realtime", "delayed", "sample")

KIND_LABELS = {
    "realtime": "リアルタイム", "delayed": "遅延データ", "eod_minute": "日次更新の分足データ",
    "daily": "日足データ", "sample": "サンプルデータ",
}

USAGE = {
    "realtime": "取引中の株価更新・AI候補選定",
    "delayed": "取引中の株価更新・AI候補選定（遅延分を考慮）",
    "eod_minute": "過去分析・バックテスト（日次更新のため、取引中の判定には使いません）",
    "daily": "日足分析・中長期トレンド",
    "sample": "開発・画面テストのみ",
}


STATE_MESSAGES = {
    "realtime": "リアルタイムのデータです",
    "delayed": "遅延データです。現在の価格とは異なる可能性があります",
    "daily": "日足のみのデータです。当日のデイトレード判定はできません",
    "eod_minute": "日次更新の分足データです（リアルタイムではありません）。過去分析・バックテスト用で、取引中の新規エントリー判定には使いません",
    "sample": "サンプル（合成）データです。検証専用で、実際の投資判断には使えません",
    "stale": "データが古いため、新規の候補を出しません。株価データを更新してください",
    "error": "最新のデータを取得できませんでした。判定を停止しています",
    "invalid": "データに不整合があるため、この銘柄を判定から除外しています",
    "insufficient": "判定に必要なデータが足りません",
    "none": "まだ株価データを取得していません。「株価データ更新」を押してください",
}


class MarketStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.stocks: dict[str, StockData] = {}
        self.indices: dict[str, IndexData] = {}
        self.updated_at: datetime | None = None
        self.version = 0

    def replace(self, stocks: dict[str, StockData], indices: dict[str, IndexData], at: datetime) -> None:
        with self._lock:
            self.stocks, self.indices, self.updated_at = stocks, indices, at
            self.version += 1

    def put(self, sd: StockData) -> None:
        """1銘柄だけ差し替える（個別銘柄の取得）。"""
        with self._lock:
            self.stocks = {**self.stocks, sd.info.code: sd}
            self.version += 1

    def get(self, code: str) -> StockData | None:
        return self.stocks.get(code)

    def quality(self, code: str, now: datetime, stale_after_sec: int) -> StockQuality:
        sd = self.stocks.get(code)
        if sd is None:
            return StockQuality("none", None, None, None, None, None, False, [], STATE_MESSAGES["none"])
        as_of = sd.as_of(now)
        expected = None
        if sd.status in ("error", "invalid", "insufficient"):
            state = sd.status
            msg = STATE_MESSAGES[state]
            if sd.error:
                msg = f"{msg}（{sd.error}）"
        elif sd.kind in ("daily", "eod_minute"):
            expected = expected_daily_date(now)
            latest = as_of.astimezone(JST).date() if as_of else None
            if sd.kind == "eod_minute":
                # 日次更新の分足は、分足そのものの対象日がそろっているかで見る（日足だけ新しくても未更新）
                minute_day = sd.minute_target_date(now)
                latest = min(latest, minute_day) if latest and minute_day else None
            if latest is not None and latest >= expected:
                state, msg = sd.kind, STATE_MESSAGES[sd.kind]
            else:
                state = "stale"
                msg = (f"未更新：取得できた最新の対象日は {latest:%m/%d} で、{expected:%m/%d} 分はまだ確認できていません"
                       "（提供元の更新待ち、または取得失敗）。新規の候補は出しません" if latest
                       else STATE_MESSAGES["stale"])
        elif sd.kind in KIND_LABELS and freshness(sd.kind, as_of, now, stale_after_sec, sd.delay_sec):
            state, msg = sd.kind, STATE_MESSAGES[sd.kind]
        else:
            state, msg = "stale", STATE_MESSAGES["stale"]
        return StockQuality(state, sd.kind, sd.source, sd.source_label, sd.fetched_at, as_of,
                            sd.from_previous, sd.issues, msg,
                            sd.daily_target_date(now), sd.minute_target_date(now), expected)


class StoreProvider(MarketDataProvider):
    """MarketStore を提供元の形で読む（既存の判定ロジックをそのまま使うため）。"""
    name = "store"
    label = "取得済みデータ"

    def __init__(self, store: MarketStore):
        self.store = store

    @property
    def capabilities(self):  # type: ignore[override]
        raise AttributeError("StoreProvider には capabilities がありません")

    def _sd(self, code: str) -> StockData:
        sd = self.store.get(code)
        if sd is None:
            raise ProviderError("この銘柄の株価データはまだ取得していません")
        return sd

    def universe(self) -> list[StockInfo]:
        return [sd.info for sd in self.store.stocks.values()]

    def stock(self, code: str) -> StockInfo | None:
        sd = self.store.get(code)
        return sd.info if sd else None

    def intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        return [b for b in self._sd(code).intraday.get(d, []) if b.t + timedelta(minutes=1) <= now]

    def daily(self, code: str, end: date, days: int) -> list[Bar]:
        return [b for b in self._sd(code).daily if b.t.date() <= end][-days:]

    def _idx(self, code: str) -> IndexData:
        idx = self.store.indices.get(code)
        if idx is None or idx.error:
            raise ProviderError(idx.error if idx and idx.error else "指数のデータは取得していません")
        return idx

    def index_intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        return [b for b in self._idx(code).intraday.get(d, []) if b.t + timedelta(minutes=1) <= now]

    def index_daily(self, code: str, end: date, days: int) -> list[Bar]:
        return [b for b in self._idx(code).daily if b.t.date() <= end][-days:]

    def quote(self, code: str, now: datetime) -> Quote:
        sd = self._sd(code)
        session = latest_session_date(now)
        today = [b for b in sd.intraday.get(session, []) if b.t + timedelta(minutes=1) <= now]
        prior_daily = [b for b in sd.daily if b.t.date() < session]
        if today:
            if not prior_daily:
                raise ProviderError("前日終値のデータがありません")
            return Quote(code, today[-1].c, prior_daily[-1].c, sd.bid, sd.ask, today[-1].t + timedelta(minutes=1))
        daily = [b for b in sd.daily if b.t.date() <= session]
        if len(daily) < 2:
            if prior_daily:  # 寄り付き前など：前日終値のみ
                return Quote(code, prior_daily[-1].c, prior_daily[-1].c, None, None,
                             datetime.combine(prior_daily[-1].t.date(), datetime.min.time(), JST) + timedelta(hours=15, minutes=30))
            raise ProviderError("株価データが足りません")
        last = daily[-1]
        return Quote(code, last.c, daily[-2].c, None, None,
                     datetime.combine(last.t.date(), datetime.min.time(), JST) + timedelta(hours=15, minutes=30))

    def status(self, now: datetime) -> DataStatus:
        return DataStatus("none", self.store.updated_at, self.name)

    def previous_close(self, code: str, session: date) -> float | None:
        prior = [b for b in self._sd(code).daily if b.t.date() <= previous_trading_day(session)]
        return prior[-1].c if prior else None
