"""J-Quants 分足（日次更新）と、1分足から5分足・15分足への集計、データの種類による判定の制御。

指示書「J-Quants分足対応と株価更新ボタンのデータ取得方式」のテスト1〜10。
J-Quants の通信は httpx.MockTransport で置き換えており、実際の API には接続していない。
"""
from datetime import date, datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.timeframes import resample
from app.data.market import JST
from app.data.providers.base import Bar, NotYetUpdated, ProviderError
from app.data.providers.jquants import JQuantsProvider, RateLimiter
from app.main import create_app
from tests.conftest import make_ctx, refresh_now
from tests.fakes import Fake, eod_minute_provider


def m(h, mi, o=100.0, hi=None, lo=None, c=None, v=100.0, va=None, d=date(2026, 12, 8)):
    return Bar(datetime(d.year, d.month, d.day, h, mi, tzinfo=JST), o, hi if hi is not None else o + 1,
               lo if lo is not None else o - 1, c if c is not None else o, v, va)


def minutes(h0, m0, h1, m1, **kw):
    """h0:m0 から h1:m1 の直前までの連続した1分足（価格は1分ごとに1円上がる）。"""
    out, t = [], h0 * 60 + m0
    while t < h1 * 60 + m1:
        p = 100.0 + len(out)
        out.append(m(t // 60, t % 60, o=p, hi=p + 2, lo=p - 2, c=p + 1, v=10.0 * (len(out) + 1),
                     va=1000.0 * (len(out) + 1), **kw))
        t += 1
    return out


# ---- J-Quants 分足（通信は模擬） ----
class JQ:
    """J-Quants V2 の応答を模擬する。12/07 が株式分割（1:2）の権利落ち日。"""

    def __init__(self, minute_status=200, minute_rows=None):
        self.minute_status, self.minute_rows = minute_status, minute_rows
        self.requests: list[httpx.Request] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        p = req.url.path
        if p.endswith("/equities/bars/daily"):
            return httpx.Response(200, json={"data": [
                {"Date": "2026-12-04", "Code": "72030", "O": 200, "H": 204, "L": 198, "C": 202, "Vo": 500,
                 "AdjFactor": 1, "AdjO": 100, "AdjH": 102, "AdjL": 99, "AdjC": 101, "AdjVo": 1000},
                {"Date": "2026-12-07", "Code": "72030", "O": 101, "H": 103, "L": 100, "C": 102, "Vo": 1200,
                 "AdjFactor": 0.5, "AdjO": 101, "AdjH": 103, "AdjL": 100, "AdjC": 102, "AdjVo": 1200},
            ]})
        if p.endswith("/equities/bars/minute"):
            if self.minute_status != 200:
                return httpx.Response(self.minute_status, json={"message": "forbidden"})
            day = req.url.params.get("from")
            rows = self.minute_rows if self.minute_rows is not None else [
                {"Date": "2026-12-04", "Time": "09:00", "Code": "72030", "O": 200, "H": 202, "L": 199, "C": 201,
                 "Vo": 500, "Va": 100_500},
                {"Date": "2026-12-04", "Time": "15:30", "Code": "72030", "O": 202, "H": 202, "L": 202, "C": 202,
                 "Vo": 300, "Va": 60_600},
                {"Date": "2026-12-07", "Time": "09:00", "Code": "72030", "O": 101, "H": 102, "L": 100, "C": 102,
                 "Vo": 700, "Va": 71_400},
            ]
            return httpx.Response(200, json={"data": [r for r in rows if day is None or r["Date"] >= day]})
        return httpx.Response(404)


def jq(api: JQ, **kw) -> JQuantsProvider:
    no_wait = RateLimiter(10_000, sleep=lambda s: None)
    return JQuantsProvider("test-key", client=httpx.Client(transport=httpx.MockTransport(api)),
                           limiter=no_wait, minute_limiter=no_wait, **kw)


def test_1_jquants_minute_fetch_ok():
    api = JQ()
    p = jq(api, minute_addon=True)
    now = datetime(2026, 12, 8, 10, 0, tzinfo=JST)
    b4 = p.intraday("7203", date(2026, 12, 4), now)
    # 分割前の日は日足の調整済み値にそろえる（価格×0.5・出来高÷0.5）。売買代金は変えない
    assert [(b.t.strftime("%H:%M"), b.o, b.c, b.v, b.va) for b in b4] == [
        ("09:00", 100.0, 100.5, 1000.0, 100_500.0), ("15:30", 101.0, 101.0, 600.0, 60_600.0)]
    b7 = p.intraday("7203", date(2026, 12, 7), now)
    assert [(b.o, b.v, b.va) for b in b7] == [(101.0, 700.0, 71_400.0)]
    minute_calls = [r for r in api.requests if r.url.path.endswith("/minute")]
    assert minute_calls and all(r.headers["x-api-key"] == "test-key" for r in minute_calls)
    roles = {r["kind"]: r for r in p.capabilities.roles()}
    assert roles["eod_minute"]["realtime_judgement"] is False
    assert "バックテスト" in roles["eod_minute"]["usage"] and "realtime" not in roles


def test_2_addon_not_contracted():
    now = datetime(2026, 12, 8, 10, 0, tzinfo=JST)
    p = jq(JQ())  # アドオンなしの設定
    with pytest.raises(ProviderError, match="アドオンの契約が必要"):
        p.intraday("7203", date(2026, 12, 7), now)
    assert p.capabilities.m1 == "none" and "未契約のため利用できません" in p.capabilities.notes
    assert [r["kind"] for r in p.capabilities.roles()] == ["daily"]
    # 設定ではアドオンありでも、API が 403 を返したら「未契約」の可能性をはっきり伝える
    p = jq(JQ(minute_status=403), minute_addon=True)
    with pytest.raises(ProviderError, match="アドオンが未契約"):
        p.intraday("7203", date(2026, 12, 7), now)


def test_3_minute_not_yet_updated():
    # 16:30 を過ぎても当日分が載っていなければ、更新済みとして扱わない
    api = JQ()
    p = jq(api, minute_addon=True)
    after = datetime(2026, 12, 8, 17, 0, tzinfo=JST)
    with pytest.raises(NotYetUpdated, match="まだ更新されていません"):
        p.intraday("7203", date(2026, 12, 8), after)
    # 当日分はザラ場中には取得しない（現在値として扱わない）
    with pytest.raises(ProviderError, match="当日の分足は取得できません"):
        p.intraday("7203", date(2026, 12, 8), datetime(2026, 12, 8, 14, 0, tzinfo=JST))
    # 後で更新されれば取得し直す
    api.minute_rows = [{"Date": "2026-12-08", "Time": "09:00", "Code": "72030", "O": 103, "H": 104, "L": 102,
                        "C": 104, "Vo": 100, "Va": 10_400}]
    assert [b.c for b in p.intraday("7203", date(2026, 12, 8), after)] == [104.0]


class NotUpdatedYet(Fake):
    """更新予定時刻を過ぎても当日分の分足がまだない提供元。"""

    def intraday(self, code, d, now):
        if d == now.date():
            raise NotYetUpdated(f"{d:%m/%d} の分足はまだ更新されていません")
        return super().intraday(code, d, now)


def test_3_refresh_marks_minute_data_as_not_updated(tmp_path):
    src = NotUpdatedYet("eodm", "日次更新の分足の提供元", latency="eod", intraday_today=False,
                        history_intraday=True, m1="native", m5="aggregated", m15="aggregated", quote=False,
                        vwap=False, min_refresh_interval_sec=3600, indices=())
    ctx = make_ctx(tmp_path, sources=[src], fixed_now="2026-12-08T17:00:00+09:00", refresh=False)
    summary = refresh_now(ctx)
    kinds = {k["kind"]: k for k in summary["data_kinds"]}
    assert kinds["eod_minute"]["status"] == "not_updated"
    assert kinds["eod_minute"]["target_date"] == "2026-12-07" and kinds["eod_minute"]["expected_date"] == "2026-12-08"
    assert "未更新" in kinds["eod_minute"]["message"]
    assert kinds["daily"]["status"] == "updated"
    q = ctx.quality("7203")
    assert q.state == "stale" and "未更新" in q.message and q.minute_target_date == date(2026, 12, 7)
    assert any(i.code == "minute_not_updated" for i in q.issues)
    assert date(2026, 12, 8) not in ctx.store.get("7203").intraday  # 空の日を保存していない


# ---- 1分足 → 5分足・15分足 ----
def test_4_resample_1m_to_5m():
    bars = minutes(9, 0, 9, 10)
    out = resample(bars, 5)
    assert [b.t.strftime("%H:%M") for b in out] == ["09:00", "09:05"]
    a = out[0]
    assert (a.o, a.h, a.l, a.c) == (100.0, 106.0, 98.0, 105.0)  # 始値=最初・高値=最大・安値=最小・終値=最後
    assert a.v == sum(b.v for b in bars[:5]) and a.va == sum(b.va for b in bars[:5])
    assert a.missing == 0 and a.confirmed
    # 売買代金が1本でも欠けていれば、合計を作らない（推測しない）
    partial = bars[:4] + [Bar(bars[4].t, bars[4].o, bars[4].h, bars[4].l, bars[4].c, bars[4].v, None)]
    assert resample(partial, 5)[0].va is None


def test_5_resample_1m_to_15m():
    bars = minutes(9, 0, 9, 30)
    out = resample(bars, 15)
    assert [b.t.strftime("%H:%M") for b in out] == ["09:00", "09:15"]
    b = out[1]
    grp = bars[15:30]
    assert (b.o, b.h, b.l, b.c) == (grp[0].o, max(x.h for x in grp), min(x.l for x in grp), grp[-1].c)
    assert b.v == sum(x.v for x in grp) and b.missing == 0


def test_6_missing_minutes_are_flagged_not_filled():
    bars = [b for b in minutes(9, 0, 9, 10) if b.t.minute not in (2, 3)]
    out = resample(bars, 5)
    assert out[0].missing == 2 and not out[0].complete
    assert out[0].v == sum(b.v for b in bars if b.t.minute < 5)  # 欠けた分を補っていない
    assert out[1].missing == 0 and out[1].complete
    # 未確定の足は、まだ来ていない分を欠けとして数えない
    live = resample(minutes(9, 0, 9, 7), 5, now=datetime(2026, 12, 8, 9, 7, tzinfo=JST))
    assert live[-1].confirmed is False and live[-1].missing == 0
    assert resample(minutes(9, 0, 9, 7), 5, drop_incomplete=True,
                    now=datetime(2026, 12, 8, 9, 7, tzinfo=JST))[-1].t.minute == 0


def test_6_bars_with_gaps_are_not_used_as_normal_bars(tmp_path):
    # 欠けのある5分足が直近にある銘柄は、AI 判定のゲート（データの欠け）で候補にしない
    src = Fake("gappy", "欠けのある提供元", broken={c: "gaps" for c in ("7203", "6758", "9984")})
    ctx = make_ctx(tmp_path, sources=[src], fixed_now="2026-12-08T10:45:00+09:00")
    from app.core.settings_model import Settings
    res = ctx.screening(Settings(), "aggressive")
    assert all(a.features.code not in ("7203", "6758", "9984") for a in res.candidates)
    with TestClient(create_app(ctx)) as c:
        a = c.get("/api/analysis/7203").json()
        gate = next(g for g in a["best"]["gates"] if g["key"] == "data_gaps")
        assert gate["passed"] is False and a["label"] == "様子見"


def test_7_no_bar_across_lunch_break():
    bars = minutes(11, 20, 11, 30) + [m(11, 30, o=120, v=5000)] + minutes(12, 30, 12, 40)
    bars.append(m(12, 0, o=999))  # 昼休みの足（不正）は集計しない
    bars.sort(key=lambda b: b.t)
    for tf in (5, 15):
        out = resample(bars, tf)
        for b in out:
            t = b.t.astimezone(JST)
            assert t.hour * 60 + t.minute < 11 * 60 + 30 or t.hour * 60 + t.minute >= 12 * 60 + 30
            assert b.h < 999
    out5 = resample(bars, 5)
    assert [b.t.strftime("%H:%M") for b in out5] == ["11:20", "11:25", "12:30", "12:35"]
    morning_last = out5[1]
    assert morning_last.c == 120 and morning_last.v == sum(b.v for b in bars if b.t.hour == 11 and b.t.minute >= 25)
    assert morning_last.missing == 0  # 前引けの板寄せの足は、前場の最後の足に含める
    out15 = resample(bars, 15)
    assert [b.t.strftime("%H:%M") for b in out15] == ["11:15", "12:30"]
    assert out15[0].missing == 5  # 11:15〜11:19 がない（昼休みとは別に、欠けとして数える）


def test_7_closing_gap_is_not_missing():
    # 15:25〜15:29 は通常約定がない（大引けの板寄せ）。欠けとして数えない
    bars = minutes(15, 20, 15, 25) + [m(15, 30, o=130, v=9000)]
    out = resample(bars, 5)
    assert [b.t.strftime("%H:%M") for b in out] == ["15:20", "15:25"]
    assert out[1].missing == 0 and out[1].c == 130 and out[1].confirmed
    assert resample(bars, 15)[0].missing == 5  # 15:15〜15:19 は欠け


# ---- データの種類による判定の制御 ----
def test_8_daily_update_minute_data_is_never_realtime(tmp_path):
    ctx = make_ctx(tmp_path, sources=[eod_minute_provider()], fixed_now="2026-12-08T10:45:00+09:00")
    q = ctx.quality("7203")
    assert q.state == "eod_minute" and q.realtime_judgement is False
    d = q.to_dict()
    assert d["kind_label"] == "日次更新の分足データ" and d["realtime_judgement"] is False
    assert d["minute_target_date"] == "2026-12-07" and d["fetched_at"].startswith("2026-12-08T10:45")
    assert "バックテスト" in d["usage"]
    assert ctx.data_status().state == "eod_minute"
    from app.core.settings_model import Settings
    res = ctx.screening(Settings(), "aggressive")
    assert res.candidates == [] and res.excluded.get("日次更新データのみ（リアルタイムではない）") == 28
    with TestClient(create_app(ctx)) as c:
        a = c.get("/api/analysis/7203").json()
        assert a["available"] is False and "リアルタイムではありません" in a["reason"]
        assert a["data"]["state"] != "realtime"
        bars = c.get("/api/stocks/7203/bars?tf=5m").json()
        assert bars["target_date"] == "2026-12-07" and bars["bars"]  # 当日ではなく対象日の分足
        assert bars["data"]["realtime_judgement"] is False
        body = c.post("/api/stocks/7203/fetch").json()
        assert body["quote"]["basis"] == "終値" and body["quote"]["target_date"] == "2026-12-07"
        st = c.get("/api/status").json()
        assert st["state"] == "eod_minute" and st["state"] != "realtime"


def test_9_old_data_produces_no_new_candidates(tmp_path):
    # 翌営業日の 16:30 を過ぎても新しい対象日を取得できていなければ「未更新」で、候補を出さない
    ctx = make_ctx(tmp_path, sources=[eod_minute_provider()], fixed_now="2026-12-08T10:45:00+09:00")
    from app.services.context import AppContext
    later = AppContext(ctx.cfg.__class__(**{**ctx.cfg.__dict__, "fixed_now": "2026-12-08T17:00:00+09:00"}),
                       ctx.db, ctx.sources)
    q = later.quality("7203")
    assert q.state == "stale" and "未更新" in q.message and "12/08" in q.message
    from app.core.settings_model import Settings
    res = later.screening(Settings(), "aggressive")
    assert res.candidates == [] and res.excluded.get("データが古い") == 28
    # 当日の分足が古いリアルタイム系のデータも同様（既存の判定）
    rt = make_ctx(tmp_path / "rt", fixed_now="2026-12-08T10:45:00+09:00")
    old = AppContext(rt.cfg.__class__(**{**rt.cfg.__dict__, "fixed_now": "2026-12-08T11:00:00+09:00"}),
                     rt.db, rt.sources)
    assert old.screening(Settings(), "aggressive").candidates == []


class Down(Fake):
    """リアルタイム API が止まっている。"""

    def _tick(self, code):
        raise ProviderError("リアルタイム API に接続できません")


def test_10_realtime_api_down_falls_back_safely(tmp_path):
    rt = Down("rt", "リアルタイムAPI", latency="realtime")
    ctx = make_ctx(tmp_path, sources=[rt, eod_minute_provider()], fixed_now="2026-12-08T10:45:00+09:00")
    q = ctx.quality("7203")
    # リアルタイムの代わりに日次更新の分足を使うが、リアルタイムとは表示せず、候補も出さない
    assert q.state == "eod_minute" and q.source == "eodm" and q.realtime_judgement is False
    from app.core.settings_model import Settings
    assert ctx.screening(Settings(), "aggressive").candidates == []
    with TestClient(create_app(ctx)) as c:
        a = c.get("/api/analysis/7203").json()
        assert a["available"] is False
        summary = c.get("/api/data/refresh/latest").json()["summary"]
    kinds = {(k["source"], k["kind"]): k for k in summary["data_kinds"]}
    assert kinds[("rt", "realtime")]["status"] == "failed"
    assert kinds[("eodm", "eod_minute")]["status"] == "updated"


def test_10_realtime_api_down_alone_shows_no_price(tmp_path):
    ctx = make_ctx(tmp_path, sources=[Down("rt", "リアルタイムAPI", latency="realtime")],
                   fixed_now="2026-12-08T10:45:00+09:00")
    q = ctx.quality("7203")
    assert q.state == "error" and ctx.data_status().state == "error"
    from app.core.settings_model import Settings
    assert ctx.screening(Settings(), "aggressive").candidates == []
    with TestClient(create_app(ctx)) as c:
        body = c.get("/api/analysis/7203").json()
        assert body["available"] is False


def test_unknown_state_produces_no_candidates(tmp_path):
    ctx = make_ctx(tmp_path, fixed_now="2026-12-08T10:45:00+09:00")
    from app.core.settings_model import Settings
    from app.core.screening import screen
    qs = ctx.qualities(ctx.now())
    for q in qs.values():
        q.state = "mystery"  # 提供元の状態が不明
    res = screen(ctx.provider, Settings(), "aggressive", ctx.now(), qualities=qs)
    assert res.candidates == [] and res.excluded.get("データ状態が不明") == 28


def test_persisted_target_dates_and_turnover(tmp_path):
    from app.db.models import StockDataStatus
    ctx = make_ctx(tmp_path, sources=[eod_minute_provider()], fixed_now="2026-12-08T17:00:00+09:00")
    with ctx.db.SessionLocal() as db:
        row = db.get(StockDataStatus, "7203")
        assert row.kind == "eod_minute"
        assert row.daily_target_date == date(2026, 12, 8) and row.minute_target_date == date(2026, 12, 8)
        assert row.fetched_at is not None  # 取得日時は対象日とは別に保存
