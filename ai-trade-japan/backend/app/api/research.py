"""研究エンジン（多角的株価予測）と AI総合予測（AITJ・6つの予測期間）。

本番の売買ロジック（100点スコア・候補判定・売買計画）は変更しない。研究結果をどの予測に使うかは、
ユーザーが承認したときだけ切り替わる。自動発注はしない。
"""
from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_ctx, get_db, require_token
from app.data.market import latest_session_date, previous_trading_day
from app.db.models import ResearchRun
from app.db.repo import aware, get_settings
from app.research import dataset as dsm
from app.research import featureset as fs
from app.research.indices import COMPONENT_LABELS, DFI_MIN, EII_WEIGHTS, INITIAL_WEIGHTS
from app.research.pit import data_catalog
from app.research.sectors import SECTOR_FOCUS, SECTOR_SOURCE, sector_of
from app.services.context import AppContext

router = APIRouter()
MUT = [Depends(require_token)]
log = logging.getLogger(__name__)

FORMULAS = [
    {"name": "予測対数収益率", "formula": "R = ln(P(t+h) / P(t))、予測価格 P̂ = P(t) × exp(R̂)"},
    {"name": "経済指標の標準化", "formula": "Z = (X − μ) / σ（μ・σ は予測時点より前に発表された値だけで計算）"},
    {"name": "RegionalScore", "formula": "Σ_r Exposure(i, r) × EconomicChange(r)（データのない地域は除く）"},
    {"name": "相対強度", "formula": "RelativeStrength = R_個別 − R_業種（または R_TOPIX）"},
    {"name": "EII", "formula": "0.30M + 0.40I + 0.20R + 0.10C（各 −100〜+100。1つでも未取得なら計算しない）"},
    {"name": "SPDI", "formula": "w1·Z(価格変化) + w2·Z(出来高) + w3·Z(売買代金) + w4·Z(VWAP乖離)。"
                                "既定は等分の重みで、出来高・売買代金の Z に価格変化の符号を掛ける版。重みは研究エンジンで検証"},
    {"name": "MAAI", "formula": "100 × 平均(tanh(R/σ) の個別・市場・業種) × (1 + max(0, 相関)) / 2"},
    {"name": "RISI", "formula": "Σ_r エクスポージャー_r × ショック_r × 感応度_r（3つそろった地域だけ）"},
    {"name": "DFI", "formula": f"100 × (0.35F + 0.30Q + 0.20C + 0.15S)。{DFI_MIN} 未満なら予測しない（方向の判断には使わない）"},
    {"name": "AITJ", "formula": "Σ w_k X_k（T 0.30・S 0.20・I 0.15・M 0.12・F 0.10・N 0.08・R 0.05 が初期値）。"
                                "X_k は構成要素の特徴量だけで学習したロジスティック回帰の 100×(2p−1)。未取得の要素は外して重みを按分"},
    {"name": "予測の確信度（目安）", "formula": "100 × clip((検証AUC − 0.5)/0.2, 0, 1) × |2p − 1|"},
]


def _run_dict(r: ResearchRun, full: bool) -> dict:
    d = {"id": r.id, "created_at": aware(r.created_at).isoformat(), "status": r.status, "approval": r.approval,
         "decided_at": aware(r.decided_at).isoformat() if r.decided_at else None, "error": r.error,
         "params": r.params, "proposal": r.proposal}
    rep = r.report or {}
    d["data_kind"] = rep.get("data_kind") or (r.params or {}).get("data_kind")
    d["summary"] = rep.get("summary")
    if full:
        d["report"] = rep
    return d


def approved_config(db: Session) -> dict | None:
    r = db.scalar(select(ResearchRun).where(ResearchRun.approval == "approved").order_by(ResearchRun.decided_at.desc())
                  .limit(1))
    if r is None or not r.proposal:
        return None
    return {"run_id": r.id, "config": r.proposal}


@router.get("/research/catalog")
def catalog(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    """データの取得状況・特徴量の定義・計算式（画面と報告書用）。"""
    return {
        "domains": [d.__dict__ for d in data_catalog(db, ctx.is_sample)],
        "features": [f.__dict__ | {"label": fs.SHORT_LABELS.get(f.name, f.name)}
                     for f in fs.INTRADAY_FEATURES + fs.DAILY_FEATURES],
        "formulas": FORMULAS,
        "components": COMPONENT_LABELS, "initial_weights": INITIAL_WEIGHTS, "eii_weights": EII_WEIGHTS,
        "horizons": [{"key": h, "label": dsm.HORIZON_LABELS[h], "group": dsm.HORIZON_GROUP[h]} for h in dsm.HORIZONS],
        "sector_source": SECTOR_SOURCE, "sector_focus": SECTOR_FOCUS,
    }


class ResearchIn(BaseModel):
    intraday_days: int = Field(60, ge=20, le=250)
    daily_days: int = Field(250, ge=150, le=1000)


def _run(ctx: AppContext, run_id: int, body: ResearchIn) -> None:
    from app.research.engine import ResearchParams, proposal_from, run_research
    with ctx.db.SessionLocal() as db:
        run = db.get(ResearchRun, run_id)
        try:
            src = ctx.backtest_source() or ctx.sources[0]
            prm = ResearchParams(end=previous_trading_day(latest_session_date(ctx.now())),
                                 intraday_days=body.intraday_days, daily_days=body.daily_days)
            rep = run_research(src, prm, get_settings(db))
            run.report, run.proposal, run.status = rep, proposal_from(rep), "done"
        except Exception as e:  # 失敗を画面に表示するため保存する
            log.exception("研究エンジンの実行に失敗")
            run.status, run.error = "error", f"研究エンジンの実行に失敗しました：{e}"
        db.commit()


@router.post("/research/runs", dependencies=MUT, status_code=202)
def start_research(body: ResearchIn, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    if db.scalar(select(ResearchRun.id).where(ResearchRun.status == "running")):
        raise HTTPException(409, "実行中の研究があります。終わってから実行してください")
    src = ctx.backtest_source() or ctx.sources[0]
    run = ResearchRun(status="running", params={**body.model_dump(), "provider": src.name,
                                                "data_kind": "sample" if src.is_sample else "real"})
    db.add(run)
    db.commit()
    threading.Thread(target=_run, args=(ctx, run.id, body), daemon=True).start()
    return _run_dict(run, False)


@router.get("/research/runs")
def list_runs(db: Session = Depends(get_db)):
    rows = db.scalars(select(ResearchRun).order_by(ResearchRun.id.desc()).limit(20)).all()
    return [_run_dict(r, False) for r in rows]


@router.get("/research/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db)):
    r = db.get(ResearchRun, run_id)
    if r is None:
        raise HTTPException(404, "研究結果が見つかりません")
    return _run_dict(r, True)


@router.post("/research/runs/{run_id}/approve", dependencies=MUT)
def approve(run_id: int, db: Session = Depends(get_db)):
    """ユーザーの承認。この研究の提案（予測期間ごとのモデル・AITJ の重み）を AI総合予測に使う。"""
    r = db.get(ResearchRun, run_id)
    if r is None:
        raise HTTPException(404, "研究結果が見つかりません")
    if r.status != "done" or not r.proposal:
        raise HTTPException(409, "完了していない研究は承認できません")
    for other in db.scalars(select(ResearchRun).where(ResearchRun.approval == "approved")).all():
        other.approval = "replaced"
    r.approval, r.decided_at = "approved", datetime.now(timezone.utc)
    db.commit()
    return _run_dict(r, False)


@router.post("/research/runs/{run_id}/reject", dependencies=MUT)
def reject(run_id: int, db: Session = Depends(get_db)):
    r = db.get(ResearchRun, run_id)
    if r is None:
        raise HTTPException(404, "研究結果が見つかりません")
    r.approval, r.decided_at = "rejected", datetime.now(timezone.utc)
    db.commit()
    return _run_dict(r, False)


@router.post("/research/active/reset", dependencies=MUT)
def reset_active(db: Session = Depends(get_db)):
    """承認を取り消して基準モデルに戻す。"""
    for other in db.scalars(select(ResearchRun).where(ResearchRun.approval == "approved")).all():
        other.approval, other.decided_at = "replaced", datetime.now(timezone.utc)
    db.commit()
    return {"ok": True}


@router.get("/stocks/{code}/ai-forecast")
def ai_forecast(code: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    """AI総合予測：AITJ と構成要素、6つの予測期間の予測、データ信頼度、根拠。"""
    from app.research.predict import build_prediction
    info = ctx.provider.stock(code)
    if info is None:
        raise HTTPException(404, "銘柄が見つかりません")
    now = ctx.now()
    q = ctx.quality(code, now)
    appr = approved_config(db)
    cfg = appr["config"] if appr else {}
    src = ctx.backtest_source() or ctx.sources[0]
    train_end = previous_trading_day(latest_session_date(now))
    base = {"code": code, "name": info.name, "sector": sector_of(code), "sector_source": SECTOR_SOURCE,
            "data": q.to_dict(), "sample": ctx.is_sample,
            "domains": [d.__dict__ for d in data_catalog(db, ctx.is_sample)]}
    if q.state in ("error", "invalid", "insufficient", "none"):
        return {**base, "status": "unavailable", "reason": f"データの状態（{q.message}）のため予測しません"}
    state, bundle = ctx.predictor.get(src, cfg, train_end, background=not ctx.cfg.research_sync_training)
    if state == "training":
        return {**base, "status": "training", "reason": "予測モデルを学習しています（初回のみ。数十秒かかります）"}
    if state == "error" or bundle is None:
        err = ctx.predictor.error(cfg, train_end, src.name)
        return {**base, "status": "unavailable", "reason": f"予測モデルを学習できませんでした：{err}"}
    try:
        pred = build_prediction(ctx.provider, bundle, code, now, q, ctx.is_sample,
                                {"run_id": appr["run_id"]} if appr else None)
    except Exception as e:
        log.exception("AI総合予測の計算に失敗")
        return {**base, "status": "unavailable", "reason": f"予測の計算に失敗しました：{e}"}
    return {**base, "status": "ready", **pred}
