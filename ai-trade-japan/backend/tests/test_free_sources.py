"""無料の公式 API からの取得（FRED・e-Stat・EDINET）。通信はモックで確かめる（実際の API は呼ばない）。"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import httpx

from app.research import sources as src
from app.research.pit import data_catalog, econ_as_of


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_no_keys_means_not_fetched(ctx):
    with ctx.db.SessionLocal() as db:
        rs = [src.fetch_fred(db, None, date(2020, 1, 1)), src.fetch_estat(db, None, []),
              src.fetch_edinet(db, None, [date(2026, 12, 7)], {"7203"})]
    assert all(r.status == "skipped" and "未取得" in r.message for r in rs)


def test_fred_vintages_are_point_in_time_and_key_not_logged(ctx, caplog):
    seen = []

    def handler(req: httpx.Request):
        seen.append(req.url.params["series_id"])
        if req.url.params["series_id"] == "CPIAUCSL":
            assert req.url.params["realtime_end"] == "9999-12-31"
            obs = [{"date": "2026-09-01", "value": "320.0", "realtime_start": "2026-10-15", "realtime_end": "2026-11-12"},
                   {"date": "2026-09-01", "value": "320.4", "realtime_start": "2026-11-13", "realtime_end": "9999-12-31"}]
        elif req.url.params["series_id"] == "DGS10":
            obs = [{"date": "2026-12-04", "value": "4.10"}, {"date": "2026-12-05", "value": "."}]
        else:
            obs = []
        return httpx.Response(200, json={"observations": obs})

    with ctx.db.SessionLocal() as db:
        r = src.fetch_fred(db, "SECRET-KEY", date(2026, 1, 1), _client(handler))
        assert r.status == "ok" and r.saved == 3
        assert "SP500" not in seen and "VIXCLS" not in seen  # 第三者の利用条件がある系列は既定で取らない
        t_before = datetime(2026, 11, 1, tzinfo=timezone.utc)
        t_after = datetime(2026, 11, 20, tzinfo=timezone.utc)
        assert econ_as_of(db, "US_CPI", t_before)[0].value == 320.0  # 改定前の時点では初回発表値
        assert econ_as_of(db, "US_CPI", t_after)[0].value == 320.4
        # 日次の市場系列は翌日の終わり（米国東部）以降に使える。欠損（"."）は保存しない
        assert econ_as_of(db, "US_10Y", datetime(2026, 12, 5, 12, tzinfo=timezone.utc)) == []
        assert econ_as_of(db, "US_10Y", datetime(2026, 12, 6, 6, tzinfo=timezone.utc))[0].value == 4.10
        # 2回目は重複して保存しない
        assert src.fetch_fred(db, "SECRET-KEY", date(2026, 1, 1), _client(handler)).saved == 0
        cat = {d.key: d for d in data_catalog(db, True)}
        assert cat["macro"].status == "available" and "US_CPI" in cat["macro"].detail
    assert "SECRET-KEY" not in caplog.text and "SECRET-KEY" not in r.message


def test_fred_http_error_reports_without_key():
    from tests.conftest import make_ctx  # noqa: F401  (ctx fixture を使わない単体確認)

    def handler(req):
        return httpx.Response(400, json={"error_message": "Bad Request. The value for variable api_key is not registered."})

    import tempfile
    from pathlib import Path
    ctx = make_ctx(Path(tempfile.mkdtemp()), refresh=False)
    with ctx.db.SessionLocal() as db:
        r = src.fetch_fred(db, "BAD-KEY", date(2026, 1, 1), _client(handler))
    assert r.status == "error" and r.saved == 0 and "HTTP 400" in r.message and "BAD-KEY" not in r.message


def test_estat_monthly_values(ctx, monkeypatch):
    monkeypatch.setenv("ESTAT_TABLES", "JP_CPI:0000000000:cdCat01=0001")
    tables = src.estat_tables_from_env()
    assert tables[0].filters == {"cdCat01": "0001"}

    def handler(req):
        assert req.url.params["cdCat01"] == "0001"
        return httpx.Response(200, json={"GET_STATS_DATA": {"STATISTICAL_DATA": {"DATA_INF": {"VALUE": [
            {"@time": "2026000909", "$": "110.5"}, {"@time": "2026000808", "$": "-"}, {"@time": "2026000000", "$": "1"}]}}}})

    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with ctx.db.SessionLocal() as db:
        r = src.fetch_estat(db, "APPID", tables, _client(handler), now=now)
        assert r.saved == 1
        # 公表日時が分からないため、取得日時より前の時点では使わない
        assert econ_as_of(db, "JP_CPI", now - timedelta(days=1)) == []
        assert econ_as_of(db, "JP_CPI", now)[0].period == "2026-09"


def test_edinet_filters_codes_and_doc_types(ctx):
    def handler(req):
        return httpx.Response(200, json={"results": [
            {"secCode": "72030", "docTypeCode": "140", "submitDateTime": "2026-11-05 15:00", "periodEnd": "2026-09-30",
             "docID": "S100XXXX", "docDescription": "四半期報告書"},
            {"secCode": "99990", "docTypeCode": "120", "submitDateTime": "2026-11-05 15:00"},
            {"secCode": "67580", "docTypeCode": "350", "submitDateTime": "2026-11-05 15:00"},
        ]})

    with ctx.db.SessionLocal() as db:
        r = src.fetch_edinet(db, "KEY", [date(2026, 11, 5)], {"7203", "6758"}, _client(handler))
        assert r.saved == 1
        from app.research.pit import fundamentals_as_of
        f = fundamentals_as_of(db, "7203", datetime(2026, 11, 6, tzinfo=timezone.utc))
        assert f and f.metrics["doc_type"] == "四半期報告書"
        assert fundamentals_as_of(db, "7203", datetime(2026, 11, 5, 5, tzinfo=timezone.utc)) is None  # 提出 15:00 JST より前
