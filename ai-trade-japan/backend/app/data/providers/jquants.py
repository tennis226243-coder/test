"""J-Quants API（日本取引所グループ）の提供元。

注意：
- 利用には J-Quants の契約とリフレッシュトークン（環境変数 JQUANTS_REFRESH_TOKEN）が必要。
- J-Quants の株価は日足で、プランにより配信が遅れる（無料プランは12週間遅れ）。
  デイトレードに必要な1分足のリアルタイム配信は提供されないため、intraday は ProviderError を返す。
  リアルタイムの1分足が必要な場合は、証券会社の API など別の提供元を実装して差し替える。
- この開発環境からは api.jquants.com に接続できないため、実際の通信は未検証。
"""
from __future__ import annotations

import time as _time
from datetime import date, datetime, timedelta

import httpx

from app.data.market import JST, trading_days_back
from app.data.providers.base import Bar, DataStatus, MarketDataProvider, ProviderError, Quote
from app.data.universe import StockInfo

BASE = "https://api.jquants.com/v1"
MARKETS = {"0111": "プライム", "0112": "スタンダード", "0113": "グロース"}


class JQuantsProvider(MarketDataProvider):
    name = "jquants"

    def __init__(self, refresh_token: str, client: httpx.Client | None = None):
        if not refresh_token:
            raise ProviderError("JQUANTS_REFRESH_TOKEN が設定されていません")
        self._refresh = refresh_token
        self._http = client or httpx.Client(timeout=20.0)
        self._id_token: str | None = None
        self._id_exp = 0.0
        self._universe: list[StockInfo] | None = None
        self._last_ok: datetime | None = None
        self._last_error: str | None = None

    def _token(self) -> str:
        if self._id_token and _time.time() < self._id_exp:
            return self._id_token
        r = self._http.post(f"{BASE}/token/auth_refresh", params={"refreshtoken": self._refresh})
        if r.status_code != 200:
            raise ProviderError(f"J-Quants の認証に失敗しました（{r.status_code}）")
        self._id_token = r.json()["idToken"]
        self._id_exp = _time.time() + 60 * 60 * 20  # ID トークンは24時間有効
        return self._id_token

    def _get(self, path: str, params: dict) -> dict:
        try:
            r = self._http.get(f"{BASE}{path}", params=params, headers={"Authorization": f"Bearer {self._token()}"})
        except httpx.HTTPError as e:
            self._last_error = "J-Quants に接続できません"
            raise ProviderError(self._last_error) from e
        if r.status_code != 200:
            self._last_error = f"J-Quants の取得に失敗しました（{r.status_code}）"
            raise ProviderError(self._last_error)
        self._last_ok = datetime.now(JST)
        self._last_error = None
        return r.json()

    def universe(self) -> list[StockInfo]:
        if self._universe is None:
            data = self._get("/listed/info", {})
            self._universe = [
                StockInfo(code=str(x["Code"])[:4], name=x["CompanyName"],
                          market=MARKETS[x["MarketCode"]],
                          shortable=str(x.get("MarginCode")) == "2",  # 2 = 貸借銘柄
                          topix100=x.get("ScaleCategory") in ("TOPIX Core30", "TOPIX Large70"),
                          base_price=0.0, daily_vol=0.0, liquidity=0.0)
                for x in data.get("info", []) if x.get("MarketCode") in MARKETS
            ]
        return self._universe

    def _daily(self, path: str, key: str, params: dict, end: date, days: int) -> list[Bar]:
        dates = trading_days_back(end, days)
        data = self._get(path, {**params, "from": dates[0].isoformat(), "to": end.isoformat()})
        bars = []
        for x in data.get(key, []):
            o, h, l, c = x.get("AdjustmentOpen", x.get("Open")), x.get("AdjustmentHigh", x.get("High")), \
                x.get("AdjustmentLow", x.get("Low")), x.get("AdjustmentClose", x.get("Close"))
            if None in (o, h, l, c):
                continue
            t = datetime.combine(date.fromisoformat(x["Date"]), datetime.min.time(), JST)
            bars.append(Bar(t, float(o), float(h), float(l), float(c),
                            float(x.get("AdjustmentVolume", x.get("Volume", 0)) or 0)))
        return bars

    def daily(self, code: str, end: date, days: int) -> list[Bar]:
        return self._daily("/prices/daily_quotes", "daily_quotes", {"code": code}, end, days)

    def index_daily(self, code: str, end: date, days: int) -> list[Bar]:
        if code != "TOPIX":
            raise ProviderError("J-Quants では日経平均株価を取得できません")
        return self._daily("/indices/topix", "topix", {}, end, days)

    def intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        raise ProviderError("J-Quants はリアルタイムの1分足を提供していません")

    def index_intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        raise ProviderError("J-Quants はリアルタイムの1分足を提供していません")

    def quote(self, code: str, now: datetime) -> Quote:
        bars = self.daily(code, now.date(), 5)
        if len(bars) < 2:
            raise ProviderError("株価を取得できませんでした")
        return Quote(code, bars[-1].c, bars[-2].c, None, None, bars[-1].t + timedelta(hours=15, minutes=30))

    def status(self, now: datetime) -> DataStatus:
        if self._last_error:
            return DataStatus("error", self._last_ok, self.name, self._last_error)
        return DataStatus("delayed", self._last_ok, self.name,
                          "J-Quants の日足データです（プランにより遅延あり）。1分足は取得できません。")
