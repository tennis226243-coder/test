"""無料データ画面の API：キーの登録（値を返さない）・形式の確認・取得の実行と間隔制限。"""
from __future__ import annotations

import os
import stat

import httpx
import pytest

from app.api import free_data
from app.research import sources as src

FRED_KEY = "abcdefghijklmnopqrstuvwxyz123456"


def _keys(body):
    return {k["name"]: k for k in body["keys"]}


def test_keys_are_saved_but_never_returned(client, ctx, caplog):
    r = client.get("/api/free-data")
    assert r.status_code == 200
    assert all(k["where"] is None for k in r.json()["keys"])
    r = client.put("/api/free-data/keys/FRED_API_KEY", json={"value": f"  {FRED_KEY}\n"})
    assert r.status_code == 200
    k = _keys(r.json())["FRED_API_KEY"]
    assert k["where"] == "app" and k["value"] is None
    assert FRED_KEY not in r.text and FRED_KEY not in client.get("/api/free-data").text
    assert FRED_KEY not in caplog.text
    path = ctx.cfg.free_keys_file
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    r = client.delete("/api/free-data/keys/FRED_API_KEY")
    assert _keys(r.json())["FRED_API_KEY"]["where"] is None


def test_wrong_format_and_unknown_name_rejected(client):
    assert client.put("/api/free-data/keys/FRED_API_KEY", json={"value": "not a key"}).status_code == 422
    assert client.put("/api/free-data/keys/ANTHROPIC_API_KEY", json={"value": "x" * 40}).status_code == 404
    assert client.put("/api/free-data/keys/ESTAT_TABLES", json={"value": "JP_CPI:abc"}).status_code == 422
    r = client.put("/api/free-data/keys/ESTAT_TABLES", json={"value": "JP_CPI:0003427113:cdCat01=0001"})
    assert r.status_code == 200 and _keys(r.json())["ESTAT_TABLES"]["value"] == "JP_CPI:0003427113:cdCat01=0001"


def test_env_takes_priority(client, monkeypatch):
    monkeypatch.setenv("EDINET_API_KEY", "x" * 32)
    assert _keys(client.get("/api/free-data").json())["EDINET_API_KEY"]["where"] == "env"


def test_token_required_for_changes(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from tests.conftest import make_ctx
    c = make_ctx(tmp_path, refresh=False, access_token="pass-123")
    with TestClient(create_app(c)) as cl:
        assert cl.put("/api/free-data/keys/FRED_API_KEY", json={"value": FRED_KEY}).status_code == 401
        assert cl.post("/api/free-data/fetch").status_code == 401
        assert cl.get("/api/free-data").status_code == 200


def test_fetch_uses_saved_keys_and_has_cooldown(client, monkeypatch):
    monkeypatch.setattr(free_data, "SYNC", True)
    seen = []

    def handler(req: httpx.Request):
        seen.append(req.url.host)
        assert req.url.params.get("api_key") == FRED_KEY
        return httpx.Response(200, json={"observations": [{"date": "2026-12-04", "value": "4.10"}]})

    real = src.fetch_all
    monkeypatch.setattr(src, "fetch_all", lambda *a, **kw: real(*a, **kw, client=httpx.Client(
        transport=httpx.MockTransport(handler))))
    client.put("/api/free-data/keys/FRED_API_KEY", json={"value": FRED_KEY})
    r = client.post("/api/free-data/fetch")
    assert r.status_code == 202
    res = {x["source"]: x for x in r.json()["fetch"]["results"]}
    assert res["FRED"]["status"] == "ok" and res["FRED"]["saved"] > 0
    assert res["e-Stat"]["status"] == "skipped" and res["EDINET"]["status"] == "skipped"
    assert FRED_KEY not in r.text
    assert set(seen) == {"api.stlouisfed.org"}
    assert r.json()["catalog"]["macro"]["status"] == "available"
    r2 = client.post("/api/free-data/fetch")
    assert r2.status_code == 429 and "分後" in r2.json()["detail"]


@pytest.mark.parametrize("raw", ["", "JP_CPI:0003427113", "JP_CPI:0003427113:cdCat01=0001,cdArea=00000;JP_IP:0003443419"])
def test_parse_estat_tables_ok(raw):
    src.parse_estat_tables(raw)
