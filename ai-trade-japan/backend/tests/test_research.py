"""研究モジュール（多角的株価予測）のテスト：先読みなし・時点管理・独自指標・検証の分割・API。"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.data.market import JST, trading_days_back
from app.data.providers.sample import SampleProvider
from app.data.universe import SAMPLE_UNIVERSE
from app.main import create_app
from app.research import dataset as dsm
from app.research import featureset as fs
from app.research import modeling as md
from app.research import ta
from app.research.indices import aitj, dfi, eii, regional_score, risi
from tests.conftest import make_ctx

SUB = [s for s in SAMPLE_UNIVERSE if s.code in ("7203", "6758", "8035", "6857", "8306", "8316")]
D = date(2026, 12, 8)


def _day(src, code, d, now=None):
    get = src.index_intraday if code in ("TOPIX", "N225") else src.intraday
    return fs.DayBars.from_1m(get(code, d, now or datetime.combine(d, datetime.max.time(), JST)), now)


# ---- 先読みなし ----
def test_past_z_excludes_current_value():
    x = np.array([1.0, 2, 3, 4, 5, 100])
    z = ta.past_z(x, 5)
    hist = x[:5]
    assert z[5] == pytest.approx((100 - hist.mean()) / hist.std())
    assert np.isnan(z[:5]).all()


def test_intraday_features_do_not_use_future_bars():
    src = SampleProvider(SUB)
    prev_d = trading_days_back(D, 2)[0]
    daily = src.daily("7203", prev_d, 120)
    tx_daily = src.index_daily("TOPIX", prev_d, 120)
    full = _day(src, "7203", D)
    prev = _day(src, "7203", prev_d)
    txf, txp, nk = _day(src, "TOPIX", D), _day(src, "TOPIX", prev_d), _day(src, "N225", D)
    X_full = fs.intraday_matrix(full, prev, daily, txf, nk, txp, tx_daily, None, 1e9)
    cut = datetime.combine(D, datetime.min.time(), JST).replace(hour=10, minute=30)
    part = _day(src, "7203", D, cut)
    txc, nkc = _day(src, "TOPIX", D, cut), _day(src, "N225", D, cut)
    X_part = fs.intraday_matrix(part, prev, daily, txc, nkc, txp, tx_daily, None, 1e9)
    n = len(part.c)
    assert 0 < n < len(full.c)
    np.testing.assert_allclose(X_part, X_full[:n], equal_nan=True, rtol=1e-9, atol=1e-12)


def test_daily_features_do_not_use_future_days():
    src = SampleProvider(SUB)
    bars = src.daily("6758", D, 200)
    tx, nk = src.index_daily("TOPIX", D, 200), src.index_daily("N225", D, 200)
    full = fs.daily_matrix(bars, tx, nk, None)
    part = fs.daily_matrix(bars[:150], tx, nk, None)
    np.testing.assert_allclose(part, full[:150], equal_nan=True, rtol=1e-9, atol=1e-12)


def test_feature_registry_documented_and_unique():
    for defs in (fs.INTRADAY_FEATURES, fs.DAILY_FEATURES):
        names = [f.name for f in defs]
        assert len(names) == len(set(names))
        for f in defs:
            assert f.definition and f.component in ("T", "S", "I", "M", "-")
            assert f.name in fs.SHORT_LABELS


# ---- データセット ----
def test_intraday_targets_never_cross_lunch_and_close_matches():
    src = SampleProvider(SUB)
    days = trading_days_back(D, 3)
    ds = dsm.build_intraday(src, [s.code for s in SUB], days, step=1)
    assert len(ds) > 0
    t = np.array([datetime.fromtimestamp(x, JST) for x in ds.t])
    for h, k in (("5m", 1), ("15m", 3), ("30m", 6)):
        ok = np.isfinite(ds.targets[h])
        # 前場の最後の k 本は目的変数を作らない（昼休みをまたぐため）
        late_am = np.array([tt.time() > (datetime(2000, 1, 1, 11, 30) - timedelta(minutes=5 * (k + 1))).time()
                            and tt.time() < datetime(2000, 1, 1, 12, 0).time() for tt in t])
        assert not (ok & late_am).any()
    row = 0
    d0 = date.fromordinal(int(ds.day[row]))
    close = src.intraday(str(ds.code[row]), d0, datetime.combine(d0, datetime.max.time(), JST))[-1].c
    assert ds.targets["close"][row] == pytest.approx(np.log(close / ds.price[row]))


# ---- 時点管理 ----
def test_econ_as_of_uses_only_values_released_before(ctx):
    from app.db.models import EconObservation, NewsItem
    from app.research.pit import econ_as_of, news_as_of, news_dedupe_key
    t0 = datetime(2026, 11, 1, tzinfo=timezone.utc)
    with ctx.db.SessionLocal() as db:
        db.add(EconObservation(series="JP_CPI", period="2026-09", revision=0, value=2.0, released_at=t0,
                               fetched_at=t0, source="test"))
        db.add(EconObservation(series="JP_CPI", period="2026-09", revision=1, value=2.4,
                               released_at=t0 + timedelta(days=30), fetched_at=t0 + timedelta(days=30), source="test"))
        db.add(NewsItem(dedupe_key=news_dedupe_key("A"), code="7203", title="A", source="test",
                        published_at=t0, fetched_at=t0 + timedelta(days=2)))
        db.commit()
        assert econ_as_of(db, "JP_CPI", t0 - timedelta(days=1)) == []
        assert econ_as_of(db, "JP_CPI", t0 + timedelta(days=10))[0].value == 2.0  # 改定前は初回発表値
        assert econ_as_of(db, "JP_CPI", t0 + timedelta(days=40))[0].value == 2.4
        # 取得日時より前の時点では、そのニュースは知り得ない
        assert news_as_of(db, "7203", t0 + timedelta(days=1)) == []
        assert len(news_as_of(db, "7203", t0 + timedelta(days=3))) == 1
    assert news_dedupe_key("トヨタ、増益！", "本文") == news_dedupe_key("トヨタ 増益", "本文")


# ---- 独自指標・統合スコア ----
def test_aitj_excludes_missing_components_and_reports_coverage():
    a = aitj({"T": 50.0, "S": -20.0, "I": None, "M": None, "R": None, "F": None, "N": None})
    assert a["value"] == pytest.approx((0.30 * 50 + 0.20 * -20) / 0.50)
    assert a["coverage"] == pytest.approx(0.50)
    assert set(a["missing"]) == {"I", "M", "R", "F", "N"}
    assert aitj({k: None for k in "TMIRSFN"})["value"] is None


def test_eii_risi_regional_do_not_fill_missing():
    assert eii(10, 20, None, 5)["value"] is None
    assert eii(10, 20, 30, 40)["value"] == pytest.approx(0.3 * 10 + 0.4 * 20 + 0.2 * 30 + 0.1 * 40)
    r = risi({"US": 0.5, "CN": 0.3}, {"US": -2.0}, {"US": 1.5, "CN": 1.0})
    assert r["value"] == pytest.approx(0.5 * -2.0 * 1.5) and r["skipped"] == ["CN"]
    assert risi({"US": 1.0}, {}, {})["value"] is None
    assert regional_score({"US": 0.6}, {"EU": 1.0}) is None


def test_dfi_gates_bad_data():
    assert dfi("realtime", 0.0, 0, 0.0, 1.0, False).value == pytest.approx(100)
    assert not dfi("stale", 0.0, 0, None, None, False).usable
    assert not dfi("eod_minute", 0.5, 1, None, None, False).usable
    assert "サンプル" in " ".join(dfi("sample", 0, 0, None, None, True).notes)


def test_spdi_signed_and_spec_versions_differ_only_in_volume_sign():
    z = np.array([[-1.0, 2.0, 2.0, -0.5]])
    assert fs.spdi_from_parts(z, signed=False)[0] == pytest.approx(0.25 * (-1 + 2 + 2 - 0.5))
    assert fs.spdi_from_parts(z, signed=True)[0] == pytest.approx(0.25 * (-1 - 2 - 2 - 0.5))


# ---- 検証の仕組み ----
def test_walk_forward_has_no_overlap_and_separate_holdout():
    days = np.repeat(np.arange(1000, 1100), 3)
    splits, dev, hold = md.walk_forward(days, 4, 0.2, embargo=5, min_train=30)
    assert splits and dev and hold
    assert dev[1] < hold[0]
    for s in splits:
        assert s.train_days[1] + 5 < s.test_days[0]  # embargo
        assert s.test_days[1] <= dev[1]


def test_auc_matches_sklearn():
    from sklearn.metrics import roc_auc_score
    rng = np.random.default_rng(1)
    y = rng.integers(0, 2, 300)
    p = np.round(rng.random(300), 2)  # 同順位を含む
    assert md.auc(y, p) == pytest.approx(roc_auc_score(y, p))


def test_trade_sim_costs_and_shorts():
    r = np.array([0.01, -0.01, 0.02])
    p = np.array([0.7, 0.3, 0.5])
    sim = md.trade_sim(r, p, np.arange(3.0), np.array([True, False, True]), 0.05, 10)
    assert sim.trades == 1 and sim.total == pytest.approx(0.01 - 0.001)  # 空売りできない銘柄の売りはしない


def test_research_engine_small_run_reports_oos_only():
    from app.core.settings_model import Settings
    from app.research.engine import ResearchParams, proposal_from, run_research
    src = SampleProvider(SUB)
    prm = ResearchParams(end=date(2026, 12, 7), intraday_days=30, daily_days=150, codes=[s.code for s in SUB],
                         horizons=["15m", "1d"], existing_samples=30, models=["lr", "lgbm"], n_folds=3)
    rep = run_research(src, prm, Settings())
    assert rep["data_kind"] == "sample" and "合成データ" in rep["disclaimers"][0]
    h = rep["horizons"]["15m"]
    assert "error" not in h, h.get("error")
    assert h["periods"]["dev"][1] < h["periods"]["holdout"][0]
    assert {"lr_all", "naive_momentum", "aitj_initial"} <= set(h["holdout"])
    assert h["selection"]["proposed"] in {c["name"] for c in h["candidates"]}
    assert "existing_comparison" in h
    prop = proposal_from(rep)
    assert set(prop) <= {"15m", "1d"}


# ---- API ----
@pytest.fixture
def small_client(tmp_path, monkeypatch):
    from app.research import predict
    monkeypatch.setattr(predict, "TRAIN_INTRADAY_DAYS", 20)
    monkeypatch.setattr(predict, "TRAIN_DAILY_DAYS", 150)
    ctx = make_ctx(tmp_path, sources=[SampleProvider(SUB)], research_sync_training=True)
    with TestClient(create_app(ctx)) as c:
        yield c, ctx


def test_ai_forecast_api(small_client):
    c, _ = small_client
    d = c.get("/api/stocks/6758/ai-forecast").json()
    assert d["status"] == "ready", d.get("reason")
    assert d["sample"] is True
    assert d["model_status"]["approved"] is False and "未承認" in d["model_status"]["label"]
    assert set(d["horizons"]) == set(dsm.HORIZONS)
    h = d["horizons"]["15m"]
    assert h["available"], h.get("reason")
    assert 0 <= h["p_up"] <= 1 and h["range"]["lo95"] <= h["pred_price"] <= h["range"]["hi95"]
    assert h["target_time"] == "2026-12-08T10:45:00+09:00"  # 10:25 の足（10:30 確定）の 3 本先 = 10:45 に確定する足
    assert set(h["aitj"]["missing"]) >= {"R", "F", "N"}
    assert h["aitj"]["coverage"] == pytest.approx(0.77)
    assert d["dfi"]["usable"]
    # 取引時間中の日次の予測は前営業日（12/07）の終値が基準で、1営業日後 = 当日 12/08 の終値
    assert d["horizons"]["1d"]["target_time"] == "2026-12-08T15:30:00+09:00"
    assert d["horizons"]["5d"]["target_time"].startswith("2026-12-14")
    missing = {x["key"] for x in d["domains"] if x["status"] == "missing"}
    assert {"macro", "news", "company", "regional"} <= missing


def test_research_approval_switches_model(small_client):
    c, ctx = small_client
    from app.db.models import ResearchRun
    with ctx.db.SessionLocal() as db:
        run = ResearchRun(status="done", params={}, report={"horizons": {}},
                          proposal={"15m": {"candidate": "lgbm_all", "aitj_weights": None}})
        db.add(run)
        db.commit()
        rid = run.id
    r = c.post(f"/api/research/runs/{rid}/approve")
    assert r.status_code == 200 and r.json()["approval"] == "approved"
    d = c.get("/api/stocks/6758/ai-forecast").json()
    assert d["model_status"]["approved"] is True
    assert d["horizons"]["15m"]["model"]["candidate"] == "lgbm_all"
    assert d["horizons"]["5m"]["model"]["candidate"] == "lr_all"  # 提案のない予測期間は基準モデル
    assert c.post("/api/research/active/reset").status_code == 200
    assert c.get("/api/stocks/6758/ai-forecast").json()["model_status"]["approved"] is False


def test_ai_forecast_outside_session_has_no_intraday(tmp_path, monkeypatch):
    from app.research import predict
    monkeypatch.setattr(predict, "TRAIN_INTRADAY_DAYS", 20)
    monkeypatch.setattr(predict, "TRAIN_DAILY_DAYS", 150)
    ctx = make_ctx(tmp_path, sources=[SampleProvider(SUB)], research_sync_training=True,
                   fixed_now="2026-12-08T17:00:00+09:00")
    with TestClient(create_app(ctx)) as c:
        d = c.get("/api/stocks/7203/ai-forecast").json()
    assert d["status"] == "ready"
    assert not d["horizons"]["5m"]["available"] and "取引時間外" in d["horizons"]["5m"]["reason"]
    # リアルタイム・サンプルの提供元は当日の日足を持たないため、大引け後は日次の予測を出さない（古い日足で過去を予測しない）
    assert not d["horizons"]["1d"]["available"] and "日足がまだない" in d["horizons"]["1d"]["reason"]


def test_research_catalog(client):
    d = client.get("/api/research/catalog").json()
    assert any(f["name"] == "AITJ" for f in d["formulas"])
    assert len(d["horizons"]) == 6
