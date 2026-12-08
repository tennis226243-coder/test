"""J-Quants 提供元（通信は httpx.MockTransport で置き換え。実際の API には接続しない）。"""
from datetime import date, datetime

import httpx
import pytest

from app.data.market import JST
from app.data.providers.base import ProviderError, RateLimitError
from app.data.providers.jquants import JQuantsProvider, RateLimiter, to_code4

MASTER = [
    {"Code": "72030", "CoName": "トヨタ自動車", "Mkt": "0111", "Mrgn": "2", "ScaleCat": "TOPIX Core30"},
    {"Code": "130A0", "CoName": "テスト", "Mkt": "0112", "Mrgn": "1", "ScaleCat": "-"},
    {"Code": "99990", "CoName": "対象外市場", "Mkt": "0105"},
]


def daily_rows(code="72030"):
    return [
        {"Date": "2026-12-03", "Code": code, "AdjO": 100, "AdjH": 102, "AdjL": 99, "AdjC": 101, "AdjVo": 1000},
        {"Date": "2026-12-04", "Code": code, "AdjO": None, "AdjH": None, "AdjL": None, "AdjC": None, "O": None,
         "H": None, "L": None, "C": None},  # 売買のない日
        {"Date": "2026-12-07", "Code": code, "AdjO": 101, "AdjH": 103, "AdjL": 100, "AdjC": 102, "AdjVo": 1200},
    ]


class Api:
    def __init__(self, status=200, body=None):
        self.requests: list[httpx.Request] = []
        self.status, self.body = status, body

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "error"})
        if self.body is not None:
            return httpx.Response(200, content=self.body)
        p = req.url.path
        if p.endswith("/equities/master"):
            return httpx.Response(200, json={"data": MASTER})
        if p.endswith("/equities/bars/daily"):
            if "pagination_key" not in req.url.params:
                return httpx.Response(200, json={"data": daily_rows()[:2], "pagination_key": "next"})
            return httpx.Response(200, json={"data": daily_rows()[2:]})
        if p.endswith("/equities/bars/minute"):
            return httpx.Response(200, json={"data": [
                {"Date": "2026-12-07", "Time": "09:00", "Code": "72030", "O": 100, "H": 101, "L": 99, "C": 100,
                 "Vo": 500},
                {"Date": "2026-12-07", "Time": "09:01", "Code": "72030", "O": 100, "H": 100, "L": 99, "C": 99,
                 "Vo": 300},
            ]})
        if p.endswith("/indices/bars/daily/topix"):
            return httpx.Response(200, json={"data": [{"Date": "2026-12-07", "O": 1, "H": 2, "L": 1, "C": 2}]})
        return httpx.Response(404)


def provider(api: Api, **kw) -> JQuantsProvider:
    no_wait = RateLimiter(10_000, sleep=lambda s: None)
    return JQuantsProvider("test-key", client=httpx.Client(transport=httpx.MockTransport(api)),
                           limiter=no_wait, minute_limiter=no_wait, **kw)


def test_code_conversion():
    assert to_code4("72030") == "7203" and to_code4("130A0") == "130A" and to_code4("7203") == "7203"


def test_requires_key_and_valid_plan():
    with pytest.raises(ProviderError):
        JQuantsProvider("")
    with pytest.raises(ProviderError):
        JQuantsProvider("k", plan="gold")


def test_universe_and_header():
    api = Api()
    p = provider(api, target_codes=["7203", "130A", "9999", "0000"])
    u = p.universe()
    assert [s.code for s in u] == ["7203", "130A"]  # プライム・スタンダード・グロース以外は除外
    assert u[0].topix100 and u[0].shortable and not u[1].shortable
    assert p.target_codes() == ["7203", "130A"]
    assert api.requests[0].headers["x-api-key"] == "test-key"
    assert str(api.requests[0].url).startswith("https://api.jquants.com/v2/")


def test_daily_follows_pagination_and_skips_empty_days():
    api = Api()
    bars = provider(api).daily("7203", date(2026, 12, 7), 5)
    assert [b.t.date().isoformat() for b in bars] == ["2026-12-03", "2026-12-07"]
    assert bars[-1].c == 102 and bars[-1].v == 1200
    assert len(api.requests) == 2 and api.requests[1].url.params["pagination_key"] == "next"


@pytest.mark.parametrize("status,cls,text", [
    (429, RateLimitError, "利用上限"),
    (401, ProviderError, "API キー"),
    (403, ProviderError, "契約プラン"),
    (500, ProviderError, "500"),
])
def test_http_errors(status, cls, text):
    p = provider(Api(status=status))
    with pytest.raises(cls, match=text):
        p.daily("7203", date(2026, 12, 7), 5)
    assert p.status(datetime.now(JST)).state == "error"


def test_bad_body():
    with pytest.raises(ProviderError, match="読み取れません"):
        provider(Api(body=b"<html>")).daily("7203", date(2026, 12, 7), 5)
    with pytest.raises(ProviderError, match="形式"):
        provider(Api(body=b'{"rows": []}')).daily("7203", date(2026, 12, 7), 5)


def test_timeout():
    def boom(req):
        raise httpx.ReadTimeout("slow", request=req)
    p = JQuantsProvider("k", client=httpx.Client(transport=httpx.MockTransport(boom)))
    with pytest.raises(ProviderError, match="タイムアウト"):
        p.daily("7203", date(2026, 12, 7), 5)


def test_minute_bars_need_addon_and_are_not_available_intraday():
    now = datetime(2026, 12, 8, 10, 0, tzinfo=JST)
    with pytest.raises(ProviderError, match="アドオン"):
        provider(Api()).intraday("7203", date(2026, 12, 7), now)
    p = provider(Api(), minute_addon=True)
    assert p.capabilities.m1 == "native" and not p.capabilities.intraday_today
    with pytest.raises(ProviderError, match="当日"):
        p.intraday("7203", date(2026, 12, 8), now)  # 当日分は 16:30 以降
    bars = p.intraday("7203", date(2026, 12, 7), now)
    assert [b.t.strftime("%H:%M") for b in bars] == ["09:00", "09:01"]


def test_capabilities_by_plan():
    free = provider(Api())
    assert free.capabilities.m1 == "none" and free.capabilities.latency == "eod"
    assert "12週間遅れ" in free.capabilities.notes and free.capabilities.indices == ()
    with pytest.raises(ProviderError, match="Light"):
        free.index_daily("TOPIX", date(2026, 12, 7), 5)
    light = provider(Api(), plan="light")
    assert light.capabilities.indices == ("TOPIX",)
    assert light.index_daily("TOPIX", date(2026, 12, 7), 5)[0].c == 2
    with pytest.raises(ProviderError, match="日経平均"):
        light.index_daily("N225", date(2026, 12, 7), 5)


def test_rate_limiter_waits_then_gives_up():
    t = [0.0]
    waits = []

    def sleep(s):
        waits.append(s)
        t[0] += s

    lim = RateLimiter(10, sleep=sleep, clock=lambda: t[0], max_wait=70)
    for _ in range(9):  # 上限の9割
        lim.acquire()
    assert waits == []
    lim.acquire()
    assert waits and 59 < waits[0] <= 61
    short = RateLimiter(10, sleep=sleep, clock=lambda: t[0], max_wait=5)
    for _ in range(9):
        short.acquire()
    with pytest.raises(RateLimitError):
        short.acquire()
