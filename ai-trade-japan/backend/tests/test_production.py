"""本番対応：送信元チェック・回数制限・Push 解除・LLM 使用量・バックテストの強化。"""
import json
import time
from datetime import date
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.ai.llm import Explainer
from app.core.backtest import metrics, run_backtest
from app.core.settings_model import Settings
from app.db.models import LlmUsage, PushSubscription
from app.main import create_app
from tests.conftest import make_ctx
from tests.fakes import Fake
from tests.test_ai import analysis

DAY = date(2026, 12, 7)


# ---- セキュリティ ----
def test_foreign_origin_is_rejected(client):
    r = client.post("/api/watchlist", json={"code": "7203"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    ok = client.post("/api/watchlist", json={"code": "7203"}, headers={"Origin": "http://localhost:3000"})
    assert ok.status_code == 201
    # 読み取りは送信元を問わない（CORS でブラウザ側が制限する）
    assert client.get("/api/watchlist", headers={"Origin": "https://evil.example"}).status_code == 200


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Cache-Control"] == "no-store"


def test_rate_limit(tmp_path):
    ctx = make_ctx(tmp_path, rate_limit_per_min=10)
    with TestClient(create_app(ctx)) as c:
        codes = [c.get("/api/health").status_code for _ in range(12)]
        assert codes[:10] == [200] * 10 and codes[-1] == 429


def test_refresh_needs_token_when_configured(tmp_path):
    ctx = make_ctx(tmp_path, access_token="secret-token", refresh=False)
    with TestClient(create_app(ctx)) as c:
        assert c.post("/api/data/refresh").status_code == 401
        r = c.post("/api/data/refresh", headers={"Authorization": "Bearer secret-token"})
        assert r.status_code == 202


# ---- Web Push の解除 ----
def test_push_unsubscribe(client, ctx):
    with ctx.db.SessionLocal() as s:
        s.add(PushSubscription(endpoint="https://push.example/abc", p256dh="k", auth="a"))
        s.commit()
    r = client.post("/api/push/unsubscribe", json={"endpoint": "https://push.example/abc"})
    assert r.json() == {"ok": True, "removed": True}
    assert client.post("/api/push/unsubscribe", json={"endpoint": "https://push.example/abc"}).json()["removed"] is False
    assert client.post("/api/push/unsubscribe", json={"endpoint": "not-a-url"}).status_code == 422


# ---- LLM の使用量記録 ----
class FakeClient:
    def __init__(self, payload=None, error=None):
        self.payload, self.error = payload, error
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        if self.error:
            raise self.error
        return SimpleNamespace(stop_reason="end_turn", model=kw["model"],
                               usage=SimpleNamespace(input_tokens=120, output_tokens=40),
                               content=[SimpleNamespace(type="text", text=json.dumps(self.payload))])


def test_llm_usage_is_recorded():
    rows = []
    ex = Explainer(None, "m", client=FakeClient({"summary": "候補です", "points": [], "risks": []}),
                   usage_sink=rows.append)
    ex.explain(analysis())
    assert rows and rows[0]["purpose"] == "explain" and rows[0]["input_tokens"] == 120 and rows[0]["ok"]


def test_llm_timeout_falls_back_and_is_recorded():
    import anthropic
    import httpx
    rows = []
    err = anthropic.APITimeoutError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    ex = Explainer(None, "m", client=FakeClient(error=err), usage_sink=rows.append)
    res = ex.explain(analysis())
    assert res.source == "template"
    assert rows[0]["ok"] is False and rows[0]["error"] == "timeout"


def test_context_stores_llm_usage(ctx):
    ctx._record_llm_usage({"purpose": "review", "model": "m", "ok": True, "error": None,
                           "input_tokens": 1, "output_tokens": 2, "latency_ms": 3})
    with ctx.db.SessionLocal() as s:
        row = s.query(LlmUsage).one()
        assert row.purpose == "review" and row.output_tokens == 2


# ---- バックテスト ----
def test_metrics_gross_values():
    m = metrics([1000, -400, 600, -200])
    assert m.gross_profit == 1600 and m.gross_loss == -600 and m.profit_factor == round(1600 / 600, 2)
    assert m.total_pnl == m.gross_profit + m.gross_loss


def test_backtest_handles_missing_minutes():
    from datetime import datetime
    from app.data.market import JST
    src = Fake(broken={c: "gaps" for c in ("7203", "6758", "8306", "9984", "6861")})
    r = run_backtest(src, Settings(), "aggressive", DAY, 1)
    eod = datetime(2026, 12, 7, 23, tzinfo=JST)
    for t in r.trades:  # 約定は必ず実在する1分足の始値で（足のない分では約定させない）
        times = {b.t.strftime("%H:%M") for b in src.intraday(t.code, DAY, eod)}
        assert t.entry_time in times and t.exit_time in times
    assert any("損切" in n for n in r.notes)


def test_backtest_skips_invalid_days():
    r = run_backtest(Fake(broken={"7203": "high_below_low"}, fail={"6758"}), Settings(), "aggressive", DAY, 1)
    assert r.skipped.get("データ不整合") == 1 and r.skipped.get("データを取得できない") == 1
    assert all(t.code not in ("7203", "6758") for t in r.trades)


def test_backtest_compare_and_kind(client):
    r = client.post("/api/backtest", json={"mode": "compare", "days": 1})
    assert r.status_code == 202
    ids = r.json()["group_ids"]
    assert len(ids) == 2
    for _ in range(400):
        runs = [client.get(f"/api/backtest/{i}").json() for i in ids]
        if all(x["status"] != "running" for x in runs):
            break
        time.sleep(0.05)
    assert {x["params"]["mode"] for x in runs} == {"cautious", "aggressive"}
    assert all(x["status"] == "done" and x["params"]["data_kind"] == "sample" for x in runs)
    assert "gross_profit" in runs[0]["result"]["metrics"]
    assert len(client.get("/api/backtest?kind=sample").json()) == 2
    assert client.get("/api/backtest?kind=real").json() == []


def test_settings_first_read_race(tmp_path):
    """初回の設定読み込みが同時に走っても失敗しない（e2e で見つかった競合）。"""
    import threading
    from app.db.repo import get_settings
    ctx = make_ctx(tmp_path, refresh=False)
    from app.db.models import AppSettings
    with ctx.db.SessionLocal() as s:
        s.query(AppSettings).delete()
        s.commit()
    errors = []

    def read():
        try:
            with ctx.db.SessionLocal() as s:
                get_settings(s)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    ts = [threading.Thread(target=read) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert errors == []
