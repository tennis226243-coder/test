import time

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_ctx


def test_health_and_overview(client):
    assert client.get("/api/health").json()["provider"] == "sample"
    st = client.get("/api/status").json()
    assert st["state"] == "sample" and st["unread"] == 0 and st["mode"] == "cautious"
    o = client.get("/api/market/overview").json()
    assert o["status"]["state"] == "sample" and o["status"]["as_of"]
    assert [i["code"] for i in o["indices"]] == ["N225", "TOPIX"]
    assert o["breadth"]["universe"] > 0


def test_screening_shape(client):
    r = client.get("/api/screening?mode=aggressive").json()
    assert r["mode"] == "aggressive" and len(r["candidates"]) <= 10
    assert r["excluded"].get("流動性不足", 0) >= 1  # 低流動のサンプル銘柄は除外
    for c in r["candidates"]:
        assert c["label"] in ("強い候補", "候補") and c["shares"] >= 100


def test_analysis_and_bars(client):
    a = client.get("/api/analysis/7203").json()
    assert a["available"] and a["best"]["plan"]["shares"] % 100 == 0
    assert sum(c["max"] for c in a["best"]["components"]) == 100
    assert client.get("/api/analysis/0000").status_code == 404
    for tf in ("1m", "3m", "5m", "15m", "30m", "1d"):
        b = client.get(f"/api/stocks/7203/bars?tf={tf}").json()
        assert b["bars"], tf
        ts = [x["time"] for x in b["bars"]]
        assert ts == sorted(ts) and len(set(ts)) == len(ts)
    assert client.get("/api/stocks/7203/bars?tf=2m").status_code == 422


def test_pre_open_analysis_not_available(tmp_path):
    ctx = make_ctx(tmp_path, fixed_now="2026-12-08T09:05:00+09:00")
    with TestClient(create_app(ctx)) as c:
        a = c.get("/api/analysis/7203").json()
        assert a["available"] is False and "データが足りません" in a["reason"]


def test_settings_validation(client):
    r = client.put("/api/settings", json={"capital": 2_000_000, "mode": "aggressive"})
    assert r.status_code == 200 and r.json()["capital"] == 2_000_000
    assert client.get("/api/settings").json()["mode"] == "aggressive"
    assert client.put("/api/settings", json={"capital": -1}).status_code == 422
    r = client.put("/api/settings", json={"cautious_candidate": 95})
    assert r.status_code == 422 and "強い候補" in r.json()["detail"]
    assert client.put("/api/settings", json={"unknown": 1}).status_code == 422
    r = client.put("/api/settings", json={"notify": {"volume_surge": False}})
    assert r.json()["notify"]["volume_surge"] is False and r.json()["notify"]["take_profit"] is True


def test_watchlist_crud(client):
    assert client.post("/api/watchlist", json={"code": "7203"}).status_code == 201
    assert client.post("/api/watchlist", json={"code": "7203"}).status_code == 409
    assert client.post("/api/watchlist", json={"code": "1234"}).status_code == 404
    assert client.post("/api/watchlist", json={"code": "abc"}).status_code == 422
    w = client.get("/api/watchlist").json()
    assert w[0]["code"] == "7203" and w[0]["price"] is not None and w[0]["label"]
    assert client.delete("/api/watchlist/7203").status_code == 204
    assert client.delete("/api/watchlist/7203").status_code == 404


def test_trades_flow_and_portfolio(client):
    r = client.post("/api/trades", json={"code": "7203", "direction": "buy", "entry_price": 3000, "shares": 100,
                                         "opened_at": "2026-12-08T09:30:00+09:00"})
    assert r.status_code == 201
    tid = r.json()["id"]
    assert client.post("/api/trades", json={"code": "7203", "direction": "buy", "entry_price": 3000,
                                            "shares": 150}).status_code == 422  # 100株単位
    assert client.post("/api/trades", json={"code": "9348", "direction": "sell", "entry_price": 800,
                                            "shares": 100}).status_code == 422  # 空売り不可
    lst = client.get("/api/trades").json()
    assert lst[0]["current_price"] is not None and lst[0]["unrealized"] is not None
    r = client.patch(f"/api/trades/{tid}/close", json={"exit_price": 3010, "exit_reason": "take_profit",
                                                       "closed_at": "2026-12-08T10:00:00+09:00"})
    assert r.status_code == 200 and r.json()["pnl"] == 1000
    assert client.patch(f"/api/trades/{tid}/close", json={"exit_price": 3010}).status_code == 409
    p = client.get("/api/portfolio/summary").json()
    assert p["today_realized"] == 1000 and p["win_rate"] == 100.0
    assert client.delete(f"/api/trades/{tid}").status_code == 204


def test_consecutive_losses_block_new_candidates(client):
    for i in range(3):
        t = client.post("/api/trades", json={"code": "7203", "direction": "buy", "entry_price": 3000,
                                             "shares": 100, "opened_at": f"2026-12-08T09:3{i}:00+09:00"}).json()
        client.patch(f"/api/trades/{t['id']}/close", json={"exit_price": 2990,
                                                           "closed_at": f"2026-12-08T09:4{i}:00+09:00"})
    r = client.get("/api/screening?mode=aggressive").json()
    assert r["risk"]["allow_new"] is False and r["candidates"] == []
    a = client.get("/api/analysis/7203").json()
    assert a["label"] == "様子見" and a["blocked_by_risk"]


def test_scan_notifications_are_deduplicated(tmp_path):
    ctx = make_ctx(tmp_path, fixed_now="2026-12-08T09:25:00+09:00")
    with TestClient(create_app(ctx)) as c:
        c.put("/api/settings", json={"mode": "aggressive"})
        first = c.post("/api/scan").json()["created"]
        assert any(n["type"] == "new_candidate" for n in first)
        assert c.post("/api/scan").json()["created"] == []  # 同じ内容は再通知しない
        n = c.get("/api/notifications").json()
        assert n["unread"] == len(first)
        c.post("/api/notifications/read", json={"all": True})
        assert c.get("/api/notifications").json()["unread"] == 0


def test_explain_template_without_key(client):
    r = client.post("/api/analysis/7203/explain").json()
    assert r["source"] == "template" and r["summary"] and "API キー" in r["note"]


def test_access_token_required_for_mutations(tmp_path):
    ctx = make_ctx(tmp_path, access_token="secret-word")
    with TestClient(create_app(ctx)) as c:
        assert c.get("/api/settings").status_code == 200
        assert c.put("/api/settings", json={"capital": 2_000_000}).status_code == 401
        assert c.put("/api/settings", json={"capital": 2_000_000},
                     headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert c.put("/api/settings", json={"capital": 2_000_000},
                     headers={"Authorization": "Bearer secret-word"}).status_code == 200


def test_push_disabled_without_vapid(client):
    assert client.get("/api/push/public-key").json() == {"enabled": False, "public_key": None}
    r = client.post("/api/push/subscribe", json={"endpoint": "https://push.example/x",
                                                 "keys": {"p256dh": "a" * 20, "auth": "b" * 12}})
    assert r.status_code == 409


def test_backtest_job(client):
    r = client.post("/api/backtest", json={"mode": "aggressive", "days": 1, "codes": ["7203", "6758"]})
    assert r.status_code == 202
    rid = r.json()["id"]
    for _ in range(120):
        b = client.get(f"/api/backtest/{rid}").json()
        if b["status"] != "running":
            break
        time.sleep(0.25)
    assert b["status"] == "done", b
    assert "win_rate" in b["metrics"] and b["result"]["days"]
    assert client.post("/api/backtest", json={"mode": "x"}).status_code == 422


def test_review_and_proposal_approval(client):
    for i in range(6):
        t = client.post("/api/trades", json={"code": "7203", "direction": "buy", "entry_price": 3000,
                                             "shares": 100, "mode": "aggressive",
                                             "opened_at": f"2026-12-0{1 + i}T09:30:00+09:00"}).json()
        client.patch(f"/api/trades/{t['id']}/close",
                     json={"exit_price": 2990, "exit_reason": "stop_loss",
                           "closed_at": f"2026-12-0{1 + i}T10:00:00+09:00"})
    r = client.post("/api/reviews", json={}).json()
    assert r["stats"]["n"] == 6 and r["narrative_source"] == "template"
    p = next(x for x in r["proposals"] if x["key"] == "aggressive_candidate")
    before = client.get("/api/settings").json()["aggressive_candidate"]
    assert client.post(f"/api/reviews/proposals/{p['id']}/approve").json()["status"] == "approved"
    after = client.get("/api/settings").json()["aggressive_candidate"]
    assert after == before + 5
    assert client.post(f"/api/reviews/proposals/{p['id']}/reject").status_code == 409
    other = next(x for x in r["proposals"] if x["key"] != "aggressive_candidate")
    assert client.post(f"/api/reviews/proposals/{other['id']}/reject").json()["status"] == "rejected"
    assert client.get("/api/settings").json()[other["key"]] == other["current_value"]  # 却下なら変わらない
    assert len(client.get("/api/reviews").json()) == 1


def test_websocket_hello(client):
    with client.websocket_connect("/ws/stream") as ws:
        assert ws.receive_json()["type"] == "hello"
