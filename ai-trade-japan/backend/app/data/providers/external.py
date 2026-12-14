"""API を使わない株価の提供元。

- csv：証券会社などから書き出した CSV を、利用者がアプリで取り込んだデータ（手動）。
  取り込んだ時点までのデータなので、性質は「日次更新」（eod）。リアルタイムとしては扱わない。
- rss：楽天証券 MARKETSPEED II RSS（利用者の PC の Excel）の値を、利用者の PC で動く中継プログラム
  （bridge/rss_bridge.py）が送ってきたデータ。中継が止まると足が更新されず「データが古い」になる。
  RSS の利用条件（個人利用・第三者への提供の禁止など）の確認は利用者が行う。

どちらもアプリの DB（external_bars など）から読む。提供元ごとに分けて保存し、混ぜない。
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select

from app.data.external import INDEX_CODES, load_bars
from app.data.market import JST
from app.data.providers.base import Bar, Capabilities, DataStatus, MarketDataProvider, ProviderError, Quote
from app.data.universe import SAMPLE_UNIVERSE, StockInfo
from app.db.models import ExternalBar, ExternalQuote, ExternalStock

KNOWN_NAMES = {s.code: s.name for s in SAMPLE_UNIVERSE if s.code != "9999"}


def _jst(dt: datetime) -> datetime:
    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    return dt.astimezone(JST)


class ExternalProvider(MarketDataProvider):
    source = "external"

    def __init__(self) -> None:
        self._db = None

    def attach(self, db) -> None:
        """AppContext から DB を受け取る。"""
        self._db = db

    def _session(self):
        if self._db is None:
            raise ProviderError(f"{self.label}：データベースに接続されていません")
        return self._db.SessionLocal()

    def universe(self) -> list[StockInfo]:
        with self._session() as db:
            meta = {r.code: r for r in db.scalars(select(ExternalStock).where(ExternalStock.source == self.source))}
            codes = set(db.scalars(select(ExternalBar.code).where(ExternalBar.source == self.source).distinct()))
        out = []
        for c in sorted((codes | set(meta)) - set(INDEX_CODES)):
            m = meta.get(c)
            name = (m.name if m and m.name else KNOWN_NAMES.get(c)) or f"銘柄 {c}"
            out.append(StockInfo(c, name, m.market if m else "不明", bool(m and m.shortable), bool(m and m.topix100),
                                 0.0, 0.0, 0.0))
        return out

    def _bars(self, code: str, tf: str, start: datetime | None = None, end: datetime | None = None) -> list[Bar]:
        with self._session() as db:
            return load_bars(db, self.source, code, tf, start, end)  # type: ignore[arg-type]

    def daily(self, code: str, end: date, days: int) -> list[Bar]:
        bars = [b for b in self._bars(code, "1d") if b.t.date() <= end]
        if not bars:
            raise ProviderError(f"{self.label}：この銘柄の日足がありません")
        return bars[-days:]

    def _minute(self, code: str, d: date, now: datetime) -> list[Bar]:
        start = datetime.combine(d, time(0), JST)
        bars = self._bars(code, "1m", start, start + timedelta(days=1) - timedelta(seconds=1))
        # まだ終わっていない足（形成中）は使わない（先読み防止）
        return [b for b in bars if b.t + timedelta(minutes=1) <= now]

    def index_daily(self, code: str, end: date, days: int) -> list[Bar]:
        return self.daily(code, end, days)

    def last_received(self) -> datetime | None:
        with self._session() as db:
            t = db.scalar(select(func.max(ExternalBar.received_at)).where(ExternalBar.source == self.source))
        return _jst(t) if t else None


class CsvProvider(ExternalProvider):
    name = "csv"
    label = "CSV の取り込み（手動）"
    source = "csv"
    capabilities = Capabilities(
        m1="native", m5="aggregated", m15="aggregated", daily="native", quote=False, volume=True, vwap=False,
        intraday_today=False, history_intraday=True, latency="eod", min_refresh_interval_sec=60,
        indices=INDEX_CODES,
        notes="証券会社などから書き出した CSV を手動で取り込んだデータ。取り込んだ時点までで、リアルタイムではありません",
    )

    def intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        bars = self._minute(code, d, now)
        if not bars:
            raise ProviderError(f"{d:%m/%d} の1分足は取り込まれていません")
        return bars

    def index_intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        return self.intraday(code, d, now)

    def quote(self, code: str, now: datetime) -> Quote:
        raise ProviderError("CSV の取り込みでは気配値はありません")

    def status(self, now: datetime) -> DataStatus:
        last = self.last_received()
        if last is None:
            return DataStatus("none", None, self.label, "CSV はまだ取り込まれていません")
        return DataStatus("daily", last, self.label, f"最終取り込み {last:%m/%d %H:%M}（手動・リアルタイムではありません）")


RSS_STALE_SEC = 120  # 中継からこの秒数届かなければ「止まっている」


class RssProvider(ExternalProvider):
    name = "rss"
    label = "楽天証券 MARKETSPEED II RSS（PC から中継）"
    source = "rss"
    capabilities = Capabilities(
        m1="native", m5="aggregated", m15="aggregated", daily="native", quote=True, volume=True, vwap=True,
        intraday_today=True, history_intraday=True, latency="realtime", min_refresh_interval_sec=30,
        indices=INDEX_CODES,
        notes="利用者の PC の Excel（MARKETSPEED II RSS）から中継プログラムが送った値。中継が止まると更新されません",
    )

    def intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        bars = self._minute(code, d, now)
        if not bars and d != now.astimezone(JST).date():
            raise ProviderError(f"{d:%m/%d} の1分足が中継されていません（Excel の1分足の本数を増やしてください）")
        return bars

    def index_intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        return self.intraday(code, d, now)

    def quote(self, code: str, now: datetime) -> Quote:
        with self._session() as db:
            r = db.scalar(select(ExternalQuote).where(ExternalQuote.source == self.source, ExternalQuote.code == code))
        if r is None:
            raise ProviderError("気配値が中継されていません")
        as_of = _jst(r.as_of)
        if (now - as_of).total_seconds() > RSS_STALE_SEC or as_of > now + timedelta(seconds=60):
            raise ProviderError("中継された気配値が古いため使いません")
        return Quote(code, r.price, r.prev_close or 0.0, r.bid, r.ask, as_of)

    def status(self, now: datetime) -> DataStatus:
        last = self.last_received()
        if last is None:
            return DataStatus("none", None, self.label, "中継プログラムからデータが届いていません")
        if (now - last).total_seconds() > RSS_STALE_SEC:
            return DataStatus("stale", last, self.label, f"中継が止まっています（最終受信 {last:%m/%d %H:%M:%S}）")
        return DataStatus("realtime", last, self.label, f"中継中（最終受信 {last:%H:%M:%S}）")
