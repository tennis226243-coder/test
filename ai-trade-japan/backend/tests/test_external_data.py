"""API を使わない株価：CSV の取り込みと MARKETSPEED II RSS の中継。"""
from __future__ import annotations

import base64
import importlib.util
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.data.external import parse_csv
from app.data.market import JST
from app.data.providers.external import CsvProvider, RssProvider
from app.main import create_app
from app.services.refresh import fetch_stock
from tests.conftest import make_ctx

NOW = datetime(2026, 12, 8, 10, 30, tzinfo=JST)  # conftest の固定時刻（ザラ場）


def _b64(text: str, enc: str = "utf-8") -> str:
    return base64.b64encode(text.encode(enc)).decode()


def _daily_csv(days: int = 30, code_col: bool = False) -> str:
    from app.data.market import trading_days_back
    ds = trading_days_back(date(2026, 12, 7), days)
    head = ("銘柄コード," if code_col else "") + "日付,始値,高値,安値,終値,出来高\n"
    rows = [("7203," if code_col else "") + f"{d:%Y/%m/%d},{2800 + i},\"{2810 + i:,}\",{2790 + i},{2805 + i},1200000"
            for i, d in enumerate(ds)]
    return head + "\n".join(rows) + "\n"


# ---- CSV の読み取り ----
def test_parse_csv_shift_jis_commas_and_reasons():
    text = "日付,時刻,始値,高値,安値,終値,出来高\n" \
           "2026/12/07,09:00,100,101,99,100,500\n" \
           "2026/12/07,09:01,100,101,99,100,300\n" \
           "2026/12/07,09:01,100,101,99,100,300\n" \
           "2026/12/07,08:30,100,101,99,100,300\n" \
           "2026/12/07,09:02,100,99,101,100,300\n" \
           "2026/12/07,09:03,-,-,-,-,0\n" \
           "2026/12/08,10:30,100,101,99,100,300\n"
    p = parse_csv(text.encode("cp932"), "1m", NOW, "7203", "start")
    assert [b.t.strftime("%H:%M") for b in p.bars["7203"]] == ["09:00", "09:01"]
    r = p.rejected
    assert r["同じ銘柄・時刻の行が重複"] == 1
    assert r["始値・終値が高値と安値の範囲外"] == 1
    assert sum(v for k, v in r.items() if k.startswith("取引時間外")) == 1
    assert r["株価・出来高が空欄または数値でない（約定がない足など）"] == 1
    assert r["まだ終わっていない、または未来の足"] == 1


def test_parse_csv_end_basis_shifts_one_minute():
    text = "日時,始値,高値,安値,終値,出来高\n2026-12-07 09:01,100,101,99,100,5\n2026-12-07 15:31,100,101,99,100,5\n"
    p = parse_csv(text.encode(), "1m", NOW, "7203", "end")
    assert [b.t.strftime("%H:%M") for b in p.bars["7203"]] == ["09:00", "15:30"]


def test_parse_csv_daily_rejects_today_before_close_and_holidays():
    text = "日付,始値,高値,安値,終値,出来高\n2026/12/06,1,1,1,1,1\n2026/12/08,1,1,1,1,1\n2026/12/07,1,1,1,1,1\n"
    p = parse_csv(text.encode(), "1d", NOW, "7203")
    assert len(p.bars["7203"]) == 1
    assert p.rejected["取引日ではない日付"] == 1 and p.rejected["まだ確定していない、または未来の日足"] == 1


# ---- CSV の取り込み API と提供元 ----
def test_import_csv_and_use_as_daily_source(tmp_path):
    ctx = make_ctx(tmp_path, sources=[CsvProvider()], refresh=False)
    with TestClient(create_app(ctx)) as c:
        r = c.post("/api/import/csv", json={"content_b64": _b64(_daily_csv(), "cp932"), "tf": "1d", "code": "7203",
                                            "filename": "toyota.csv"})
        assert r.status_code == 200, r.text
        assert r.json()["saved"] == 30 and r.json()["codes"] == ["7203"]
        # 同じファイルをもう一度：重複して保存しない
        assert c.post("/api/import/csv", json={"content_b64": _b64(_daily_csv()), "tf": "1d", "code": "7203"}
                      ).json()["saved"] == 0
        s = c.get("/api/import/summary").json()
        assert s["enabled"] and s["stocks"][0]["code"] == "7203" and s["stocks"][0]["name"] == "トヨタ自動車"
        assert s["stocks"][0]["daily"]["rows"] == 30
        # 1分足は時刻の意味の指定が必須
        assert c.post("/api/import/csv", json={"content_b64": _b64("x"), "tf": "1m", "code": "7203"}).status_code == 422
        assert c.post("/api/import/csv", json={"content_b64": _b64("x"), "tf": "1d", "code": "ABC"}).status_code == 422
    src = ctx.sources[0]
    assert [i.code for i in src.universe()] == ["7203"]
    f = fetch_stock(src, src.universe()[0], NOW)
    assert f.status == "ok", f.error
    assert len(f.daily) == 30 and f.intraday == {}
    assert src.capabilities.latency == "eod"  # 手動取り込みはリアルタイムとして扱わない
    with TestClient(create_app(ctx)) as c:
        assert c.delete("/api/import/csv/7203").json()["deleted"] == 30
        assert c.get("/api/import/summary").json()["stocks"] == []


def test_import_requires_token_when_set(tmp_path):
    ctx = make_ctx(tmp_path, sources=[CsvProvider()], refresh=False, access_token="pw-1")
    with TestClient(create_app(ctx)) as c:
        body = {"content_b64": _b64(_daily_csv()), "tf": "1d", "code": "7203"}
        assert c.post("/api/import/csv", json=body).status_code == 401
        assert c.post("/api/import/csv", json=body, headers={"Authorization": "Bearer pw-1"}).status_code == 200


# ---- RSS の中継 ----
def _push_payload(now: datetime = NOW, minutes: int = 20):
    from app.data.market import trading_days_back
    bars = [{"code": "7203", "tf": "1d", "t": f"{d:%Y-%m-%d}T00:00:00", "o": 2800, "h": 2820, "l": 2790, "c": 2810,
             "v": 1e6} for d in trading_days_back(date(2026, 12, 7), 25)]
    for d in trading_days_back(date(2026, 12, 7), 4):
        for m in range(30):
            t = datetime.combine(d, datetime.min.time()) + timedelta(hours=9, minutes=m)
            bars.append({"code": "7203", "tf": "1m", "t": t.isoformat(), "o": 2810, "h": 2812, "l": 2808, "c": 2811,
                         "v": 1000})
    start = datetime(2026, 12, 8, 9, 0)
    for m in range(91):  # 09:00〜10:30（10:30 は形成中）
        t = start + timedelta(minutes=m)
        bars.append({"code": "7203", "tf": "1m", "t": t.isoformat(), "o": 2810, "h": 2815, "l": 2805, "c": 2812,
                     "v": 1000})
    quotes = [{"code": "7203.T", "price": 2812, "prev_close": 2810, "bid": 2811.5, "ask": 2812, "as_of": "2026-12-08T10:29:58"}]
    return {"bars": bars, "quotes": quotes, "stocks": [{"code": "7203", "name": "トヨタ自動車"}]}


def test_bridge_push_and_realtime_source(tmp_path):
    ctx = make_ctx(tmp_path, sources=[RssProvider()], refresh=False)
    with TestClient(create_app(ctx)) as c:
        assert c.get("/api/bridge/status").json()["state"] == "none"
        p = _push_payload()
        p["bars"].append({"code": "7203", "tf": "1m", "t": "2026-12-08T11:00:00", "o": 1, "h": 1, "l": 1, "c": 1, "v": 1})
        r = c.post("/api/bridge/push", json=p)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["saved"] == 25 + 120 + 90 and j["quotes"] == 1
        assert any("未来" in x["reason"] for x in j["rejected"])
        # 同じ足は置き換え（値が変わったときだけ更新）
        p2 = {"bars": [dict(p["bars"][-3], c=2813, h=2815)], "quotes": [], "stocks": []}
        assert c.post("/api/bridge/push", json=p2).json()["updated"] == 1
        st = c.get("/api/bridge/status").json()
        assert st["state"] == "realtime" and st["stocks"][0]["minute"]["rows"] == 210
    src = ctx.sources[0]
    f = fetch_stock(src, src.universe()[0], NOW)
    assert f.status == "ok", (f.error, f.issues)
    today = f.intraday[date(2026, 12, 8)]
    assert today[-1].t.strftime("%H:%M") == "10:29"  # 形成中の 10:30 の足は使わない
    assert f.bid == 2811.5 and f.ask == 2812
    # 中継が止まると status は stale
    assert src.status(NOW + timedelta(minutes=5)).state == "stale"
    # 気配が古ければ使わない
    with pytest.raises(Exception):
        src.quote("7203", NOW + timedelta(minutes=5))


def test_bridge_rejects_when_disabled_or_remote_without_token(tmp_path):
    ctx = make_ctx(tmp_path, refresh=False)  # sample のみ
    with TestClient(create_app(ctx)) as c:
        assert c.post("/api/bridge/push", json={"bars": []}).status_code == 409
    ctx2 = make_ctx(tmp_path / "b", sources=[RssProvider()], refresh=False)
    with TestClient(create_app(ctx2), client=("192.168.1.20", 5000)) as c:
        r = c.post("/api/bridge/push", json={"bars": []})
        assert r.status_code == 403 and "合言葉" in r.json()["detail"]
    with TestClient(create_app(ctx2), client=("127.0.0.1", 5000)) as c:
        # フロントエンドの転送を通った要求（送信元は 127.0.0.1 に見える）は合言葉なしでは受け付けない
        assert c.post("/api/bridge/push", json={"bars": []}, headers={"x-forwarded-host": "app.example"}).status_code == 403
        assert c.post("/api/bridge/push", json={"bars": []}).status_code == 200
    ctx3 = make_ctx(tmp_path / "c", sources=[RssProvider()], refresh=False, access_token="pw-2")
    with TestClient(create_app(ctx3), client=("192.168.1.20", 5000)) as c:
        assert c.post("/api/bridge/push", json={"bars": []}).status_code == 401
        assert c.post("/api/bridge/push", json={"bars": []}, headers={"Authorization": "Bearer pw-2"}).status_code == 200


def test_bridge_files_are_served(client):
    r = client.get("/api/bridge/files/rss_bridge.py")
    assert r.status_code == 200 and "MARKETSPEED II" in r.text
    assert client.get("/api/bridge/files/../app/config.py").status_code == 404
    assert client.get("/api/bridge/files/secret.ini").status_code == 404


# ---- 中継プログラム（Windows 用）の読み取り部分 ----
def _bridge():
    path = Path(__file__).resolve().parents[2] / "bridge" / "rss_bridge.py"
    spec = importlib.util.spec_from_file_location("rss_bridge", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_bridge_parses_excel_like_values():
    br = _bridge()
    from datetime import timezone as tz
    rows = [
        ["銘柄コード", 7203.0, "トヨタ自動車"],
        [None, None, None],
        ["日付", "時刻", "始値", "高値", "安値", "終値", "出来高"],
        [datetime(2026, 12, 8, 0, 0, tzinfo=tz.utc), 9 / 24, 2800.0, 2810.0, 2795.0, 2805.0, 12000.0],
        [datetime(2026, 12, 8, 0, 0, tzinfo=tz.utc), datetime(1899, 12, 30, 9, 1, tzinfo=tz.utc), 2805, 2806, 2804, 2805, 100],
        ["2026/12/08", "09:02", None, None, None, None, None],  # 約定なし
        ["銘柄コード", "6758.T"],
        ["日付", "時刻", "始値", "高値", "安値", "終値", "出来高"],
        ["2026/12/08", "09:01", 3600, 3601, 3599, 3600, 50],
    ]
    bars, names, skipped = br.parse_bars(rows, "1m", "start")
    assert [(b["code"], b["t"]) for b in bars] == [("7203", "2026-12-08T09:00:00"), ("7203", "2026-12-08T09:01:00"),
                                                   ("6758", "2026-12-08T09:01:00")]
    assert names == {"7203": "トヨタ自動車"} and skipped == 1
    end, _, _ = br.parse_bars(rows, "1m", "end")
    assert end[0]["t"] == "2026-12-08T08:59:00"
    assert "直して" in br.bar_time_hint(end) and "start" in br.bar_time_hint(bars)
    q, qn, qs = br.parse_quotes([["銘柄コード", "銘柄名称", "現在値", "現在値詳細時刻", "最良買気配値", "最良売気配値"],
                                 [7203, "トヨタ自動車", 2805, "10:44:58", 2804.5, 2805],
                                 [6758, "ソニーG", 3600, None, 3599, 3600]], date(2026, 12, 8))
    assert q == [{"code": "7203", "price": 2805.0, "prev_close": None, "bid": 2804.5, "ask": 2805.0,
                  "as_of": "2026-12-08T10:44:58"}] and qs == 1


def test_bridge_sends_only_changes_and_end_to_end(tmp_path):
    br = _bridge()
    ch = br.Changes()
    p = {"bars": [{"code": "7203", "tf": "1m", "t": "2026-12-08T09:00:00", "o": 1, "h": 1, "l": 1, "c": 1, "v": 1,
                   "va": None}], "quotes": [], "stocks": []}
    d = ch.diff(p)
    assert len(d["bars"]) == 1
    ch.mark(d)
    assert ch.diff(p)["bars"] == []
    p["bars"][0]["c"] = 1.0
    p["bars"][0]["v"] = 2
    assert len(ch.diff(p)["bars"]) == 1
    # 設定ファイルの確認：1分足のシートは bar_time が必須
    ini = tmp_path / "b.ini"
    ini.write_text("[server]\nurl=http://x\n[excel]\nworkbook=a.xlsx\n[sheet:1分足]\nkind=bars_1m\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        br.Config(str(ini))
    ini.write_text("[server]\nurl=http://x\n[excel]\nworkbook=a.xlsx\n[sheet:1分足]\nkind=bars_1m\nbar_time=start\n"
                   "[sheet:Q]\nkind=quotes\n", encoding="utf-8")
    cfg = br.Config(str(ini))
    sheets = {"1分足": [["日付", "時刻", "始値", "高値", "安値", "終値", "出来高", "銘柄コード"],
                        ["2026/12/08", "09:00", 1, 1, 1, 1, 1, "7203"]],
              "Q": [["銘柄コード", "現在値", "現在値詳細時刻"], ["7203", 1, "09:00:30"]]}
    out = br.collect(cfg, reader=lambda wb, sh: sheets[sh], today=date(2026, 12, 8))
    assert len(out["bars"]) == 1 and len(out["quotes"]) == 1


def test_full_refresh_with_rss_and_csv(tmp_path):
    from tests.conftest import refresh_now
    ctx = make_ctx(tmp_path, sources=[RssProvider(), CsvProvider()], refresh=False)
    with TestClient(create_app(ctx)) as c:
        assert c.post("/api/bridge/push", json=_push_payload()).status_code == 200
        c.post("/api/import/csv", json={"content_b64": _b64(_daily_csv()), "tf": "1d", "code": "6758"})
    s = refresh_now(ctx)
    assert s["status"] == "done", s["message"]
    rss, csv_ = ctx.store.stocks["7203"], ctx.store.stocks["6758"]
    assert (rss.source, rss.kind, rss.status) == ("rss", "realtime", "ok")
    assert (csv_.source, csv_.kind) == ("csv", "daily")  # 手動取り込みはリアルタイムにならない
    assert ctx.quality("6758").state != "realtime"
