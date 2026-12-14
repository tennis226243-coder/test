"""J-Quants API V2（JPX総研）の提供元。公式仕様 https://jpx-jquants.com/ja/spec に基づく。

確認できた仕様（2026-12 時点、公式ドキュメント）：
- ベース URL https://api.jquants.com/v2/ 、認証は `x-api-key` ヘッダー（V1 のトークン方式は廃止）。
- 個人投資家専用。商用利用・第三者への提供は利用規約で禁止。
- 日足（/equities/bars/daily）は毎営業日 16:30 頃に更新。Free プランは12週間遅れ。
- 分足（/equities/bars/minute、公式仕様 https://jpx-jquants.com/ja/spec/eq-bars-minute を 2026-12-12 に確認）：
  - 「株価 分足・ティック」アドオンの契約が必要（ベースプランのみでは使えない）。格納期間は2年前まで。
  - 項目：Date, Time（各1分の開始時刻・JST）, Code, O, H, L, C, Vo（出来高・株）, Va（売買代金・円）。
  - 更新は日次 16:30 頃（目安。保証されず、更新完了を知らせる API もない）。**ザラ場中の当日分足は取得できない**。
  - 約定のない分は返されない。前引け・大引けの板寄せは 11:30・15:30 の足。15:25〜15:29 は通常足がない。
  - 価格は**調整前**（株式分割等を反映しない）。日足の調整済み値（Adj*）とそろえるため、日足の AdjFactor から
    累積調整係数を作って分足に掛ける（公式「調整済み株価の計算方法」の手順。出来高はライツイシュー分を除いた係数で割る）。
- レート制限（リクエスト/分）：Free 5・Light 60・Standard 120・Premium 500、分足アドオンは別枠 60。
  429 には Retry-After が付かないため、1〜2分待つ必要がある。
- TOPIX 日足は Light 以上。日経平均株価は提供されない。

この開発環境では API キーがないため、実際の通信は未検証（モックでの単体テストのみ）。
"""
from __future__ import annotations

import threading
import time as _time
from collections import deque
from datetime import date, datetime, time, timedelta

import httpx

from app.data.market import JST, is_trading_day, previous_trading_day, trading_days_back
from app.data.providers.base import (
    Bar, Capabilities, DataStatus, MarketDataProvider, NotYetUpdated, ProviderError, Quote, RateLimitError,
)
from app.data.universe import StockInfo

BASE = "https://api.jquants.com/v2"
MARKETS = {"0111": "プライム", "0112": "スタンダード", "0113": "グロース"}
PLAN_LIMITS = {"free": 5, "light": 60, "standard": 120, "premium": 500}
MINUTE_ADDON_LIMIT = 60
TOPIX_PLANS = {"light", "standard", "premium"}
DAILY_UPDATE = time(16, 30)  # 日足・分足の更新時刻の目安


def to_code4(code: str) -> str:
    """J-Quants の5桁コード（末尾0）を4桁に。"""
    code = str(code)
    return code[:4] if len(code) == 5 and code.endswith("0") else code


class RateLimiter:
    """1分間のスライディングウィンドウでリクエスト数を制限する（提供元の上限を超えないため）。"""

    def __init__(self, per_minute: int, sleep=_time.sleep, clock=_time.monotonic, max_wait: float = 70.0):
        self.per_minute = max(1, int(per_minute * 0.9))  # 上限の9割まで
        self._q: deque[float] = deque()
        self._lock = threading.Lock()
        self._sleep, self._clock, self.max_wait = sleep, clock, max_wait

    def acquire(self) -> None:
        with self._lock:
            now = self._clock()
            while self._q and now - self._q[0] >= 60:
                self._q.popleft()
            if len(self._q) >= self.per_minute:
                wait = 60 - (now - self._q[0]) + 0.05
                if wait > self.max_wait:
                    raise RateLimitError("J-Quants の利用上限に近いため、取得を中断しました")
                self._sleep(wait)
                now = self._clock()
                while self._q and now - self._q[0] >= 60:
                    self._q.popleft()
            self._q.append(now)


class JQuantsProvider(MarketDataProvider):
    name = "jquants"
    label = "J-Quants API（JPX総研）"

    def __init__(self, api_key: str, plan: str = "free", minute_addon: bool = False,
                 target_codes: list[str] | None = None, client: httpx.Client | None = None,
                 limiter: RateLimiter | None = None, minute_limiter: RateLimiter | None = None):
        if not api_key:
            raise ProviderError("JQUANTS_API_KEY が設定されていません")
        if plan not in PLAN_LIMITS:
            raise ProviderError(f"JQUANTS_PLAN は {', '.join(PLAN_LIMITS)} のいずれかにしてください")
        self._key = api_key
        self.plan = plan
        self.minute_addon = minute_addon
        self._targets = target_codes or []
        self._http = client or httpx.Client(timeout=20.0)
        self._limiter = limiter or RateLimiter(PLAN_LIMITS[plan])
        self._minute_limiter = minute_limiter or RateLimiter(MINUTE_ADDON_LIMIT)
        self._universe: list[StockInfo] | None = None
        self._universe_day: date | None = None
        self._daily_cache: dict[str, list[Bar]] = {}
        self._minute_cache: dict[tuple[str, date], list[Bar]] = {}
        # 銘柄ごとの調整係数：(取得範囲の開始日, [(日付, 価格用係数, 出来高用係数)])
        self._adj: dict[str, tuple[date, list[tuple[date, float, float]]]] = {}
        self._last_ok: datetime | None = None
        self._last_error: str | None = None
        self.capabilities = Capabilities(
            m1="native" if minute_addon else "none",
            m5="aggregated" if minute_addon else "none",  # 1分足から集計（提供元に5分足・15分足はない）
            m15="aggregated" if minute_addon else "none",
            daily="native", quote=False, volume=True, vwap=False,
            intraday_today=False, history_intraday=minute_addon, latency="eod",
            min_refresh_interval_sec=3600,  # データは1日1回（16:30頃）しか更新されない
            indices=("TOPIX",) if plan in TOPIX_PLANS else (),
            notes=("日足は毎営業日16:30頃に更新" + ("（Freeプランは12週間遅れ）" if plan == "free" else "")
                   + "。ザラ場中の当日データは取得できません。"
                   + ("分足は日次更新（16:30頃・前営業日まで・2年分）で、過去分析・バックテスト用。"
                      if minute_addon else "分足は「株価 分足・ティック」アドオン未契約のため利用できません。")
                   + "日経平均株価は提供されません。"),
        )

    # ---- 通信 ----
    def _get(self, path: str, params: dict, minute: bool = False) -> list[dict]:
        """ページ送りをたどって data 配列をすべて返す。"""
        out: list[dict] = []
        params = dict(params)
        for _ in range(200):
            (self._minute_limiter if minute else self._limiter).acquire()
            try:
                r = self._http.get(f"{BASE}{path}", params=params, headers={"x-api-key": self._key})
            except httpx.TimeoutException as e:
                self._last_error = "J-Quants の応答がありません（タイムアウト）"
                raise ProviderError(self._last_error) from e
            except httpx.HTTPError as e:
                self._last_error = "J-Quants に接続できません"
                raise ProviderError(self._last_error) from e
            if r.status_code == 429:
                self._last_error = "J-Quants の利用上限に達しました。2分ほど待ってから更新してください"
                raise RateLimitError(self._last_error)
            if r.status_code in (401, 403):
                self._last_error = (("J-Quants の分足を取得できません。「株価 分足・ティック」アドオンが未契約か、"
                                     f"API キーが無効です（{r.status_code}）") if minute else
                                    ("J-Quants の API キーが無効か、契約プランではこのデータを取得できません"
                                     f"（{r.status_code}）"))
                raise ProviderError(self._last_error)
            if r.status_code != 200:
                self._last_error = f"J-Quants の取得に失敗しました（{r.status_code}）"
                raise ProviderError(self._last_error)
            try:
                body = r.json()
            except ValueError as e:
                self._last_error = "J-Quants の応答を読み取れません"
                raise ProviderError(self._last_error) from e
            data = body.get("data")
            if not isinstance(data, list):
                self._last_error = "J-Quants の応答の形式が想定と異なります"
                raise ProviderError(self._last_error)
            out += data
            key = body.get("pagination_key")
            if not key:
                break
            params["pagination_key"] = key
        self._last_ok = datetime.now(JST)
        self._last_error = None
        return out

    # ---- 銘柄 ----
    def universe(self) -> list[StockInfo]:
        today = datetime.now(JST).date()
        if self._universe is None or self._universe_day != today:
            rows = self._get("/equities/master", {})
            self._universe = [
                StockInfo(code=to_code4(x["Code"]), name=str(x.get("CoName", "")),
                          market=MARKETS[x["Mkt"]], shortable=str(x.get("Mrgn")) == "2",
                          topix100=x.get("ScaleCat") in ("TOPIX Core30", "TOPIX Large70"),
                          base_price=0.0, daily_vol=0.0, liquidity=0.0)
                for x in rows if x.get("Mkt") in MARKETS and x.get("Code")
            ]
            self._universe_day = today
        return self._universe

    def target_codes(self) -> list[str]:
        known = {s.code for s in self.universe()}
        return [c for c in self._targets if c in known]

    # ---- 日足 ----
    @staticmethod
    def _bar_daily(x: dict) -> Bar | None:
        # 分割等で過去が変わらないよう調整済みの値を使う。取引のない日（値が null）は足を作らない。
        vals = [x.get(k) for k in ("AdjO", "AdjH", "AdjL", "AdjC")]
        if any(v is None for v in vals):
            vals = [x.get(k) for k in ("O", "H", "L", "C")]
        if any(v is None for v in vals):
            return None
        vol = x.get("AdjVo", x.get("Vo"))
        t = datetime.combine(date.fromisoformat(x["Date"]), datetime.min.time(), JST)
        return Bar(t, *(float(v) for v in vals), float(vol or 0))

    def daily(self, code: str, end: date, days: int) -> list[Bar]:
        dates = trading_days_back(end, days)
        rows = self._get("/equities/bars/daily", {"code": code, "from": dates[0].isoformat(),
                                                   "to": end.isoformat()})
        rows = [x for x in rows if to_code4(x.get("Code", code)) == code]
        self._remember_adj(code, dates[0], rows)
        bars = [b for b in (self._bar_daily(x) for x in rows) if b]
        bars.sort(key=lambda b: b.t)
        return bars

    # ---- 株式分割等の調整（分足を日足の調整済み値にそろえる） ----
    def _remember_adj(self, code: str, start: date, rows: list[dict]) -> None:
        factors = []
        for x in rows:
            try:
                f = float(x.get("AdjFactor") or 1.0)
            except (TypeError, ValueError):
                f = 1.0
            # ライツイシュー（権利落種類 3）の係数は出来高の調整に使わない（公式の計算方法）
            fv = 1.0 if str(x.get("ExRT", "")) == "3" else f
            if f != 1.0 or fv != 1.0:
                factors.append((date.fromisoformat(x["Date"]), f, fv))
        cached = self._adj.get(code)
        if cached is None or start <= cached[0]:
            self._adj[code] = (start, factors)

    def _ensure_adj(self, code: str, start: date) -> None:
        """start 以降の調整係数を手元にそろえる（なければ日足を取得する）。"""
        cached = self._adj.get(code)
        if cached is not None and cached[0] <= start:
            return
        end = self._available_until(datetime.now(JST))
        n, d = 1, end
        while d > start:
            d = previous_trading_day(d)
            n += 1
        self.daily(code, end, n + 1)

    def _cum_factor(self, code: str, d: date) -> tuple[float, float]:
        """d の値に掛ける累積係数（d より新しい日付の AdjFactor の積）。"""
        pm = vm = 1.0
        for fd, f, fv in self._adj.get(code, (d, []))[1]:
            if fd > d:
                pm *= f
                vm *= fv
        return pm, vm

    def index_daily(self, code: str, end: date, days: int) -> list[Bar]:
        if code != "TOPIX":
            raise ProviderError("J-Quants では日経平均株価を取得できません")
        if self.plan not in TOPIX_PLANS:
            raise ProviderError("TOPIX の日足は J-Quants の Light プラン以上で取得できます")
        dates = trading_days_back(end, days)
        rows = self._get("/indices/bars/daily/topix", {"from": dates[0].isoformat(), "to": end.isoformat()})
        bars = []
        for x in rows:
            if None in (x.get("O"), x.get("H"), x.get("L"), x.get("C")):
                continue
            t = datetime.combine(date.fromisoformat(x["Date"]), datetime.min.time(), JST)
            bars.append(Bar(t, float(x["O"]), float(x["H"]), float(x["L"]), float(x["C"]), 0.0))
        bars.sort(key=lambda b: b.t)
        return bars

    # ---- 分足（アドオン・前営業日まで） ----
    @staticmethod
    def _bar_minute(x: dict) -> Bar | None:
        if None in (x.get("O"), x.get("H"), x.get("L"), x.get("C"), x.get("Time")):
            return None
        hh, mm = str(x["Time"]).split(":")
        t = datetime.combine(date.fromisoformat(x["Date"]), time(int(hh), int(mm)), JST)
        va = x.get("Va")
        return Bar(t, float(x["O"]), float(x["H"]), float(x["L"]), float(x["C"]), float(x.get("Vo") or 0),
                   float(va) if va is not None else None)

    @staticmethod
    def _adjust(b: Bar, pm: float, vm: float) -> Bar:
        if pm == 1.0 and vm == 1.0:
            return b
        r = (lambda v: round(v * pm, 1)) if pm != 1.0 else (lambda v: v)
        return Bar(b.t, r(b.o), r(b.h), r(b.l), r(b.c), b.v / vm if vm else b.v, b.va)  # 売買代金は変えない

    def _available_until(self, now: datetime) -> date:
        """now の時点で J-Quants に載っている最新の営業日（16:30 頃の更新を目安にする）。"""
        now = now.astimezone(JST)
        d = now.date()
        if is_trading_day(d) and now.time() >= DAILY_UPDATE:
            return d
        return previous_trading_day(d)

    def prefetch(self, codes: list[str], start: date, end: date) -> None:
        if not self.minute_addon:
            return
        for code in codes:
            self._ensure_adj(code, start)
            rows = self._get("/equities/bars/minute", {"code": code, "from": start.isoformat(),
                                                       "to": end.isoformat()}, minute=True)
            by_day: dict[date, list[Bar]] = {}
            for x in rows:
                if to_code4(x.get("Code", code)) != code:
                    continue
                b = self._bar_minute(x)
                if b:
                    by_day.setdefault(b.t.date(), []).append(b)
            d = start
            while d <= end:
                if is_trading_day(d):
                    pm, vm = self._cum_factor(code, d)
                    self._minute_cache[(code, d)] = sorted((self._adjust(b, pm, vm) for b in by_day.get(d, [])),
                                                           key=lambda b: b.t)
                d += timedelta(days=1)

    def intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        if not self.minute_addon:
            raise ProviderError("J-Quants の分足は「株価 分足・ティック」アドオンの契約が必要です")
        newest = self._available_until(now)
        if d > newest:
            raise ProviderError("J-Quants ではザラ場中の当日の分足は取得できません（16:30頃に更新）")
        if (code, d) not in self._minute_cache or (d == newest and not self._minute_cache[(code, d)]):
            self.prefetch([code], d, d)
        bars = self._minute_cache.get((code, d), [])
        if not bars and d == newest:
            # 更新予定時刻を過ぎていても、実際に取得できるまでは更新済みとして扱わない
            raise NotYetUpdated(f"J-Quants の {d:%m/%d} の分足はまだ更新されていません"
                                "（16:30頃の更新予定。取得を確認できるまでは未更新として扱います）")
        return [b for b in bars if b.t + timedelta(minutes=1) <= now]

    def index_intraday(self, code: str, d: date, now: datetime) -> list[Bar]:
        raise ProviderError("J-Quants は指数の分足を提供していません")

    def quote(self, code: str, now: datetime) -> Quote:
        bars = self.daily(code, self._available_until(now), 5)
        if len(bars) < 2:
            raise ProviderError("株価を取得できませんでした")
        last = bars[-1]
        return Quote(code, last.c, bars[-2].c, None, None, datetime.combine(last.t.date(), time(15, 30), JST))

    def status(self, now: datetime) -> DataStatus:
        if self._last_error:
            return DataStatus("error", self._last_ok, self.name, self._last_error)
        return DataStatus("daily", self._last_ok, self.name, self.capabilities.notes)
