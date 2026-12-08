"""公開データの扱い。

利用規約で自動取得とアプリ内表示が明示的に許可されている公開データ提供元は、調査時点で見つかっていない
（docs/DATA_SOURCES.md）。そのため PublicDataProvider は自動取得を行わず、許可が確認できない
サイトは「ブラウザで確認するためのリンク」だけを表示する。スクレイピングは行わない。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from app.data.providers.base import Capabilities, DataStatus, MarketDataProvider, ProviderError, Quote
from app.data.universe import StockInfo


@dataclass(frozen=True)
class PublicSource:
    name: str
    label: str
    url_template: str  # {code} を銘柄コードに置き換える
    auto_fetch_allowed: bool  # 規約で自動取得が許可されていることを人間が確認済みか
    note: str


# 自動取得の許可を確認していないため、すべてリンク表示のみ
PUBLIC_SOURCES: list[PublicSource] = [
    PublicSource("yahoo", "Yahoo!ファイナンス", "https://finance.yahoo.co.jp/quote/{code}.T", False,
                 "ブラウザで確認（自動取得はしません）"),
    PublicSource("kabutan", "株探", "https://kabutan.jp/stock/?code={code}", False,
                 "ブラウザで確認（自動取得はしません）"),
    PublicSource("nikkei", "日本経済新聞", "https://www.nikkei.com/nkd/company/?scode={code}", False,
                 "ブラウザで確認（自動取得はしません）"),
]


def links_for(code: str) -> list[dict]:
    return [{"name": s.name, "label": s.label, "url": s.url_template.format(code=code), "note": s.note}
            for s in PUBLIC_SOURCES]


class PublicDataProvider(MarketDataProvider):
    """自動取得が許可された公開データ用（該当なしのため、取得はすべてエラー）。"""
    name = "public"
    label = "公開データ（自動取得が許可された提供元なし）"
    capabilities = Capabilities(
        m1="none", m5="none", m15="none", daily="none", quote=False, volume=False, vwap=False,
        intraday_today=False, history_intraday=False, latency="eod", min_refresh_interval_sec=3600,
        notes="自動取得が許可された公開データ提供元は確認できていません。リンク表示のみです。",
    )
    _MSG = "自動取得が許可された公開データ提供元はありません"

    def __init__(self) -> None:
        self.sources = [s for s in PUBLIC_SOURCES if s.auto_fetch_allowed]

    def universe(self) -> list[StockInfo]:
        return []

    def intraday(self, code: str, d: date, now: datetime):
        raise ProviderError(self._MSG)

    def daily(self, code: str, end: date, days: int):
        raise ProviderError(self._MSG)

    def index_intraday(self, code: str, d: date, now: datetime):
        raise ProviderError(self._MSG)

    def index_daily(self, code: str, end: date, days: int):
        raise ProviderError(self._MSG)

    def quote(self, code: str, now: datetime) -> Quote:
        raise ProviderError(self._MSG)

    def status(self, now: datetime) -> DataStatus:
        return DataStatus("none", None, self.name, self._MSG)
