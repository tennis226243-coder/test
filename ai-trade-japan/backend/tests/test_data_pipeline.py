"""株価データ更新・データ品質チェック・照合・データ状態による判定の制御。"""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.data.market import JST
from app.data.providers.base import Bar
from app.data.quality import check_bars, check_code, cross_check, freshness, has_invalid
from app.db.models import JobLock
from app.main import create_app
from app.services.context import AppContext
from app.services.refresh import acquire_lock, release_lock
from tests.conftest import make_ctx, refresh_now
from tests.fakes import Fake, eod_provider

NOW = datetime(2026, 12, 8, 10, 30, tzinfo=JST)


def bar(h, m, o=100.0, hi=101.0, lo=99.0, c=100.5, v=1000.0, d=date(2026, 12, 8)):
    return Bar(datetime(d.year, d.month, d.day, h, m, tzinfo=JST), o, hi, lo, c, v)


# ---- データ品質チェック ----
@pytest.mark.parametrize("bars,code", [
    ([bar(9, 0, o=0, lo=0)], "nonpositive_price"),
    ([bar(9, 0, hi=98, lo=99)], "high_below_low"),
    ([bar(9, 0, o=105)], "ohlc_out_of_range"),
    ([bar(9, 0, v=-1)], "negative_volume"),
    ([bar(9, 0), bar(9, 0)], "duplicate_bar"),
    ([bar(9, 1), bar(9, 0)], "unordered"),
    ([bar(16, 0)], "out_of_session"),
    ([bar(11, 45)], "out_of_session"),
    ([bar(10, 45)], "future_bar"),
    ([bar(9, 0, o=500, hi=500, lo=500, c=500)], "abnormal_move"),
])
def test_quality_detects_invalid_1m(bars, code):
    issues = check_bars(bars, "1m", NOW, prev_close=100.0)
    assert has_invalid(issues)
    assert code in {i.code for i in issues}


def test_quality_accepts_valid_data_and_auction_bars():
    bars = [bar(9, 0), bar(9, 1), bar(11, 30, o=100, hi=100, lo=100, c=100)]
    assert check_bars(bars, "1m", datetime(2026, 12, 8, 12, 0, tzinfo=JST), prev_close=100.0) == []
    daily = [Bar(datetime(2026, 12, d, tzinfo=JST), 100, 101, 99, 100, 1) for d in (3, 4, 7)]
    assert check_bars(daily, "1d", NOW) == []
    weekend = [Bar(datetime(2026, 12, 6, tzinfo=JST), 100, 101, 99, 100, 1)]
    assert {i.code for i in check_bars(weekend, "1d", NOW)} == {"non_trading_day"}


def test_code_validation():
    assert check_code("7203") == [] and check_code("130A") == []
    assert check_code("72031")[0].level == "invalid" and check_code("")[0].code == "bad_code"


def test_freshness_rules():
    asof = datetime(2026, 12, 8, 10, 29, tzinfo=JST)
    assert freshness("realtime", asof, datetime(2026, 12, 8, 10, 31, tzinfo=JST), 180)
    assert not freshness("realtime", asof, datetime(2026, 12, 8, 10, 40, tzinfo=JST), 180)
    assert freshness("delayed", asof, datetime(2026, 12, 8, 10, 45, tzinfo=JST), 180, delay_sec=20 * 60)
    # 昼休み中は前場の終わりまでのデータがあれば新しい
    assert freshness("sample", datetime(2026, 12, 8, 11, 30, tzinfo=JST), datetime(2026, 12, 8, 12, 10, tzinfo=JST), 180)
    # 日足：16:30 前は前営業日、以降は当日の日足が必要
    prev_close = datetime(2026, 12, 7, 15, 30, tzinfo=JST)
    assert freshness("daily", prev_close, datetime(2026, 12, 8, 15, 0, tzinfo=JST), 180)
    assert not freshness("daily", prev_close, datetime(2026, 12, 8, 17, 0, tzinfo=JST), 180)
    assert not freshness("realtime", None, NOW, 180)


def test_cross_check_compares_only_same_timestamps():
    a = [bar(9, 0, c=100.0), bar(9, 1, c=100.0)]
    same = [bar(9, 0, c=100.2), bar(9, 1, c=100.1)]
    far = [bar(9, 0, c=100.0), bar(9, 1, c=99.0, lo=98)]
    other_times = [bar(9, 2), bar(9, 3)]
    assert cross_check("7203", a, same, "1m", 0.5, "A", "B").code == "crosscheck_ok"
    w = cross_check("7203", a, far, "1m", 0.5, "A", "B")
    assert w.level == "warning" and "A を採用" in w.message
    assert cross_check("7203", a, other_times, "1m", 0.5, "A", "B").code == "crosscheck_skipped"


# ---- 更新の流れ ----
def test_refresh_partial_failure_keeps_good_data(tmp_path):
    src = Fake(broken={"6758": "high_below_low"}, fail={"8306"})
    ctx = make_ctx(tmp_path, sources=[src], fixed_now="2026-12-08T10:45:00+09:00", refresh=False)
    r = refresh_now(ctx)
    assert r["status"] == "partial"
    assert r["stocks"]["invalid"] == 1 and r["stocks"]["failed"] == 1 and r["stocks"]["ok"] == 26
    assert ctx.quality("6758").state == "invalid" and ctx.quality("8306").state == "error"
    assert ctx.quality("7203").state == "sample"
    res = ctx.screening(__settings(ctx), "aggressive")
    assert res.excluded.get("データ不整合") == 1 and res.excluded.get("取得エラー") == 1
    assert {a.features.code for a in res.candidates + res.watch}.isdisjoint({"6758", "8306"})
    src_sum = r["sources"][0]
    assert src_sum["ok"] == 26 and src_sum["invalid"] == 1 and src_sum["failed"] == 1


def test_failed_refresh_does_not_show_old_price_as_current(tmp_path):
    src = Fake()
    ctx = make_ctx(tmp_path, sources=[src], fixed_now="2026-12-08T10:45:00+09:00")
    assert ctx.quality("7203").state == "sample"
    src.fail = {"7203"}
    refresh_now(ctx)
    q = ctx.quality("7203")
    assert q.state == "error" and q.from_previous  # 前回のデータは残すが「取得失敗」
    with TestClient(create_app(ctx)) as c:
        w = c.post("/api/watchlist", json={"code": "7203"})
        assert w.status_code == 201
        item = c.get("/api/watchlist").json()[0]
        assert item["price"] is None and item["data_state"] == "error" and item["error"]
        a = c.get("/api/analysis/7203").json()
        assert a["available"] is False and a["data"]["state"] == "error"
        movers = c.get("/api/market/overview").json()
        assert "7203" not in [m["code"] for m in movers["gainers"] + movers["losers"]]


def test_priority_and_cross_check_between_sources(tmp_path):
    a = Fake("a", "提供元A")
    b = Fake("b", "提供元B", factor=1.03)
    ctx = make_ctx(tmp_path, sources=[a, b], fixed_now="2026-12-08T10:45:00+09:00")
    sd = ctx.store.get("7203")
    assert sd.source == "a"  # 優先順位が高い方を採用（平均しない）
    assert any(i.code == "crosscheck_mismatch" for i in sd.issues)
    with ctx.db.SessionLocal() as s:
        from app.db.repo import get_settings, save_settings
        save_settings(s, get_settings(s).model_copy(update={"source_priority": ["b", "a"]}))
    refresh_now(ctx)
    assert ctx.store.get("7203").source == "b"


def test_rate_limit_aborts_source_without_losing_others(tmp_path):
    src = Fake(rate_limit_after=40)
    ctx = make_ctx(tmp_path, sources=[src], fixed_now="2026-12-08T10:45:00+09:00", refresh=False)
    r = refresh_now(ctx)
    assert r["status"] == "partial" and "利用上限" in r["message"]
    assert r["stocks"]["ok"] > 0 and r["stocks"]["failed"] > 0
    assert src.calls < 60  # 上限に達した後は問い合わせ続けない


def test_stale_data_blocks_new_candidates(tmp_path):
    ctx = make_ctx(tmp_path, fixed_now="2026-12-08T10:45:00+09:00")
    settings = __settings(ctx)
    assert ctx.screening(settings, "aggressive").candidates
    later = AppContext(ctx.cfg.__class__(**{**ctx.cfg.__dict__, "fixed_now": "2026-12-08T11:00:00+09:00"}),
                       ctx.db, ctx.sources)
    assert later.data_status().state == "stale"
    res = later.screening(settings, "aggressive")
    assert res.candidates == [] and res.excluded.get("データが古い") == 28
    with TestClient(create_app(later)) as c:
        a = c.get("/api/analysis/7203").json()
        assert a["data"]["state"] == "stale" and a["label"] == "様子見" and a["blocked_by_data"]


def test_daily_only_provider(tmp_path):
    ctx = make_ctx(tmp_path, sources=[eod_provider()], fixed_now="2026-12-08T10:45:00+09:00")
    assert ctx.data_status().state == "daily"
    res = ctx.screening(__settings(ctx), "aggressive")
    assert res.candidates == [] and res.excluded.get("日足のみ") == 28
    with TestClient(create_app(ctx)) as c:
        a = c.get("/api/analysis/7203").json()
        assert a["available"] is False and "日足のみ" in a["reason"]
        assert a["daily_summary"]["close"] > 0 and a["daily_summary"]["trend"]
        # 日足しかないのに分足を作り出していない
        assert c.get("/api/stocks/7203/bars?tf=5m").json()["bars"] == []
        assert c.get("/api/stocks/7203/bars?tf=1d").json()["bars"]
        r = c.post("/api/backtest", json={"mode": "aggressive", "days": 1})
        assert r.status_code == 409 and "日足のみ" in r.json()["detail"]
        r = c.put("/api/settings", json={"refresh_interval_sec": 60})
        assert r.status_code == 422 and "3600" in r.json()["detail"]


def test_delayed_data_is_reference_only(tmp_path):
    src = Fake("delayed", "遅延テスト", latency="delayed", delay_sec=20 * 60)
    ctx = make_ctx(tmp_path, sources=[src], fixed_now="2026-12-08T10:45:00+09:00")
    settings = __settings(ctx)
    res = ctx.screening(settings, "aggressive")
    assert res.candidates and all(a.reference_only for a in res.candidates)
    excl = ctx.screening(settings.model_copy(update={"delayed_policy": "exclude"}), "aggressive")
    assert excl.candidates == [] and excl.excluded.get("遅延データ") == 28
    from app.db.repo import save_settings
    from app.services.signals import run_scan
    with ctx.db.SessionLocal() as s:
        save_settings(s, settings.model_copy(update={"mode": "aggressive"}))
    created = run_scan(ctx)
    assert any(n["type"] == "new_candidate" for n in created)
    assert all(n["type"] != "entry_ready" for n in created)  # 遅延データではエントリー可能を知らせない
    assert all("遅延データ" in n["title"] for n in created if n["type"] == "new_candidate")


def test_store_survives_restart(tmp_path):
    ctx = make_ctx(tmp_path, fixed_now="2026-12-08T10:45:00+09:00")
    again = AppContext(ctx.cfg, ctx.db, ctx.sources)
    assert again.data_status().state == "sample"
    assert again.store.get("7203").daily == ctx.store.get("7203").daily
    assert again.store.get("7203").intraday == ctx.store.get("7203").intraday


# ---- 更新ボタン（API）と二重実行の防止 ----
def test_refresh_api_flow(tmp_path):
    ctx = make_ctx(tmp_path, fixed_now="2026-12-08T10:45:00+09:00", refresh=False)
    with TestClient(create_app(ctx)) as c:
        assert c.get("/api/data/status").json()["status"]["state"] == "none"
        assert c.get("/api/screening").json()["candidates"] == []
        r = c.post("/api/data/refresh")
        assert r.status_code == 202
        run_id = r.json()["run_id"]
        for _ in range(200):
            run = c.get(f"/api/data/refresh/{run_id}").json()
            if run["status"] != "running":
                break
            import time
            time.sleep(0.05)
        assert run["status"] == "done" and run["summary"]["stocks"]["ok"] == 28
        assert run["summary"]["screening"]["scanned"] == 28
        st = c.get("/api/data/status").json()
        assert st["status"]["state"] == "sample" and st["last_run"]["id"] == run_id
        assert st["sources"][0]["capabilities"]["m1"] == "native"
        assert [o["value"] for o in st["refresh"]["options"]] == [0, 30, 60, 300]
        r2 = c.post("/api/data/refresh")  # 直後の連打は待たせる
        assert r2.status_code in (409, 429)
        assert c.get("/api/data/refresh/latest").json()["id"] == run_id
        links = c.get("/api/stocks/7203/links").json()["links"]
        assert links and all(lk["url"].startswith("https://") for lk in links)


def test_lock_prevents_double_run(tmp_path):
    ctx = make_ctx(tmp_path, refresh=False)
    now = datetime.now(timezone.utc)
    with ctx.db.SessionLocal() as db:
        assert acquire_lock(db, "a", 60, now)
        assert not acquire_lock(db, "b", 60, now)
        # 期限切れのロックは引き継げる
        assert acquire_lock(db, "c", 60, now + timedelta(seconds=120))
        release_lock(db, "c")
        assert db.get(JobLock, "data_refresh") is None


def test_running_refresh_returns_409(tmp_path):
    ctx = make_ctx(tmp_path, refresh=False)
    with ctx.db.SessionLocal() as db:
        acquire_lock(db, "someone", 600, datetime.now(timezone.utc))
    with TestClient(create_app(ctx)) as c:
        r = c.post("/api/data/refresh")
        assert r.status_code == 409 and "更新中" in r.json()["detail"]


def test_settings_refresh_interval_and_priority(client):
    assert client.put("/api/settings", json={"refresh_interval_sec": 30}).status_code == 200
    assert client.put("/api/settings", json={"refresh_interval_sec": 45}).status_code == 422
    r = client.put("/api/settings", json={"source_priority": ["jquants"]})
    assert r.status_code == 422 and "提供元" in r.json()["detail"]


def test_sample_and_real_sources_cannot_mix():
    from app.config import Config
    from app.data.providers.base import ProviderError
    from app.data.providers.registry import make_sources
    with pytest.raises(ProviderError):
        make_sources(Config(data_sources=["jquants", "sample"], jquants_api_key="x"))
    with pytest.raises(ProviderError):
        make_sources(Config(data_sources=["realtime"]))


def __settings(ctx):
    from app.db.repo import get_settings
    with ctx.db.SessionLocal() as s:
        return get_settings(s)


# ---- 個別銘柄の株価取得 ----
def test_fetch_single_stock(tmp_path):
    ctx = make_ctx(tmp_path, fixed_now="2026-12-08T10:45:00+09:00", refresh=False)
    with TestClient(create_app(ctx)) as c:
        r = c.post("/api/stocks/7203/fetch")
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "トヨタ自動車" and body["data"]["state"] == "sample"
        assert body["quote"]["price"] > 0 and body["quote"]["as_of"].startswith("2026-12-08T10:4")
        assert body["data"]["fetched_at"] and body["sources_tried"][0]["status"] == "ok"
        # 取得した銘柄だけが手元にあり、分析できる
        assert set(ctx.store.stocks) == {"7203"}
        assert c.get("/api/analysis/7203").json()["available"] is True
        # 連続取得は間隔を空ける・存在しない銘柄・形式エラー
        assert c.post("/api/stocks/7203/fetch").status_code == 429
        assert c.post("/api/stocks/0000/fetch").status_code == 404
        assert c.post("/api/stocks/72031/fetch").status_code == 422
    # 全体の更新でも、個別に取得した銘柄は更新対象に残る
    refresh_now(ctx)
    assert "7203" in ctx.store.stocks and len(ctx.store.stocks) == 28


def test_fetch_single_failure_hides_price(tmp_path):
    src = Fake(fail={"6758"})
    ctx = make_ctx(tmp_path, sources=[src], fixed_now="2026-12-08T10:45:00+09:00", refresh=False)
    with TestClient(create_app(ctx)) as c:
        body = c.post("/api/stocks/6758/fetch").json()
        assert body["quote"] is None and body["data"]["state"] == "error" and body["note"]


def test_fetch_single_daily_only(tmp_path):
    ctx = make_ctx(tmp_path, sources=[eod_provider()], fixed_now="2026-12-08T17:00:00+09:00", refresh=False)
    with TestClient(create_app(ctx)) as c:
        body = c.post("/api/stocks/7203/fetch").json()
        assert body["data"]["state"] == "daily"
        assert body["quote"]["basis"] == "終値" and body["quote"]["as_of"].startswith("2026-12-08T15:30")


def test_fetch_single_blocked_while_refreshing(tmp_path):
    ctx = make_ctx(tmp_path, refresh=False)
    with ctx.db.SessionLocal() as db:
        acquire_lock(db, "someone", 600, datetime.now(timezone.utc))
    with TestClient(create_app(ctx)) as c:
        assert c.post("/api/stocks/7203/fetch").status_code == 409
