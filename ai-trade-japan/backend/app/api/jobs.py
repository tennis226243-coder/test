"""走査・バックテスト・AI反省会。"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_ctx, get_db, require_token
from app.core.backtest import run_backtest
from app.core.review import ClosedTrade, propose, proposals_to_dicts, review_stats
from app.core.settings_model import TUNABLE_KEYS, Settings
from app.data.market import latest_session_date
from app.data.quality import expected_daily_date
from app.db.models import BacktestRun, Review, ReviewProposal, Trade
from app.db.repo import aware, get_settings, save_settings
from app.schemas import BacktestIn, ReviewIn
from app.services.context import AppContext
from app.services.signals import run_scan

router = APIRouter()
MUT = [Depends(require_token)]
log = logging.getLogger(__name__)
_bt_lock = threading.Lock()


@router.post("/scan", dependencies=MUT)
def scan(ctx: AppContext = Depends(get_ctx)):
    created = run_scan(ctx)
    return {"created": created, "scanned_at": ctx.now().isoformat(), "error": ctx.last_scan_error}


# ---- バックテスト ----
def _bt_dict(r: BacktestRun, full: bool) -> dict:
    d = {"id": r.id, "created_at": aware(r.created_at).isoformat(), "status": r.status, "params": r.params,
         "metrics": r.metrics, "error": r.error}
    if full:
        d["result"] = r.result
    return d


def _run_bt(ctx: AppContext, run_ids: list[int], modes: list[str], body: BacktestIn, settings: Settings) -> None:
    src = ctx.backtest_source()
    for run_id, mode in zip(run_ids, modes):
        with ctx.db.SessionLocal() as db:
            run = db.get(BacktestRun, run_id)
            try:
                if src is None:
                    raise RuntimeError("過去の分足を取得できるデータ提供元がありません")
                end = latest_session_date(ctx.now())
                if not src.capabilities.intraday_today:
                    end = expected_daily_date(ctx.now())  # 分足は前営業日までしか取得できない
                res = run_backtest(src, settings, mode, end, body.days, body.codes)
                d = res.to_dict()
                run.status, run.metrics, run.result = "done", d["metrics"], d
            except Exception as e:  # 結果画面に失敗を表示するため保存する
                log.exception("バックテスト失敗")
                run.status, run.error = "error", f"バックテストに失敗しました：{e}"
            db.commit()


@router.post("/backtest", dependencies=MUT, status_code=202)
def start_backtest(body: BacktestIn, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    if db.scalar(select(BacktestRun.id).where(BacktestRun.status == "running")):
        raise HTTPException(409, "実行中のバックテストがあります。終わってから実行してください")
    src = ctx.backtest_source()
    if src is None:
        raise HTTPException(409, "日足のみのデータ提供元では、デイトレードのバックテストは実行できません"
                                 "（過去の分足が必要です。J-Quants の場合は分足アドオンが必要）")
    settings = get_settings(db)
    modes = ["cautious", "aggressive"] if body.mode == "compare" else [body.mode]
    group = uuid.uuid4().hex[:12] if body.mode == "compare" else None
    data_kind = "sample" if src.is_sample else "real"
    runs = []
    for m in modes:
        run = BacktestRun(status="running", params={**body.model_dump(), "mode": m, "group": group,
                                                     "provider": src.name, "provider_label": src.label,
                                                     "data_kind": data_kind, "settings": settings.model_dump()})
        db.add(run)
        runs.append(run)
    db.commit()
    threading.Thread(target=_run_bt, args=(ctx, [r.id for r in runs], modes, body, settings), daemon=True).start()
    out = _bt_dict(runs[0], False)
    out["group_ids"] = [r.id for r in runs]
    return out


@router.get("/backtest")
def list_backtests(kind: str | None = None, db: Session = Depends(get_db)):
    rows = db.scalars(select(BacktestRun).order_by(BacktestRun.id.desc()).limit(60)).all()
    if kind in ("sample", "real"):  # サンプルと実データの成績を分けて表示する
        rows = [r for r in rows if (r.params or {}).get("data_kind", "sample") == kind]
    rows = rows[:20]
    return [_bt_dict(r, False) for r in rows]


@router.get("/backtest/{run_id}")
def get_backtest(run_id: int, db: Session = Depends(get_db)):
    r = db.get(BacktestRun, run_id)
    if r is None:
        raise HTTPException(404, "バックテストが見つかりません")
    return _bt_dict(r, True)


# ---- AI反省会 ----
def _review_dict(r: Review, props: list[ReviewProposal]) -> dict:
    return {"id": r.id, "created_at": aware(r.created_at).isoformat(), "period_from": r.period_from,
            "period_to": r.period_to, "stats": r.stats, "narrative": r.narrative,
            "narrative_source": r.narrative_source,
            "proposals": [{"id": p.id, "key": p.key, "current_value": p.current_value,
                           "proposed_value": p.proposed_value, "reason": p.reason, "status": p.status}
                          for p in props]}


@router.post("/reviews", dependencies=MUT, status_code=201)
def create_review(body: ReviewIn, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    rows = db.scalars(select(Trade).where(Trade.closed_at.is_not(None))).all()
    items = []
    for t in rows:
        day = aware(t.closed_at).date().isoformat()
        if (body.period_from and day < body.period_from) or (body.period_to and day > body.period_to):
            continue
        opened = aware(t.opened_at)
        items.append(ClosedTrade(
            direction=t.direction, mode=t.mode, pnl=t.pnl or 0, exit_reason=t.exit_reason or "manual",
            hold_minutes=int((aware(t.closed_at) - opened).total_seconds() // 60), hour=opened.hour,
            triggers=t.triggers or [], entry_price=t.entry_price, planned_low=t.planned_entry_low,
            planned_high=t.planned_entry_high, score=t.score))
    stats = review_stats(items)
    settings = get_settings(db)
    proposals = propose(stats, settings)
    r = ctx.explainer.review(stats)
    review = Review(period_from=body.period_from, period_to=body.period_to, stats=stats,
                    narrative=r.content["narrative"], narrative_source=r.source)
    db.add(review)
    db.flush()
    props = [ReviewProposal(review_id=review.id, **p) for p in proposals_to_dicts(proposals)]
    db.add_all(props)
    db.commit()
    return _review_dict(review, props)


@router.get("/reviews")
def list_reviews(db: Session = Depends(get_db)):
    rows = db.scalars(select(Review).order_by(Review.id.desc()).limit(20)).all()
    return [_review_dict(r, db.scalars(select(ReviewProposal).where(ReviewProposal.review_id == r.id)).all())
            for r in rows]


@router.post("/reviews/proposals/{pid}/{action}", dependencies=MUT)
def decide(pid: int, action: str, db: Session = Depends(get_db)):
    if action not in ("approve", "reject"):
        raise HTTPException(404, "操作が見つかりません")
    p = db.get(ReviewProposal, pid)
    if p is None:
        raise HTTPException(404, "提案が見つかりません")
    if p.status != "pending":
        raise HTTPException(409, "この提案はすでに判断済みです")
    if action == "approve":
        if p.key not in TUNABLE_KEYS:
            raise HTTPException(422, "この項目は提案から変更できません")
        cur = get_settings(db).model_dump()
        value = int(p.proposed_value) if isinstance(cur[p.key], int) else p.proposed_value
        try:
            save_settings(db, Settings.model_validate({**cur, p.key: value}))
        except ValidationError as e:
            raise HTTPException(422, "提案の値が現在の設定と矛盾するため適用できません") from e
    p.status = "approved" if action == "approve" else "rejected"
    p.decided_at = datetime.now(timezone.utc)
    db.commit()
    return {"id": p.id, "status": p.status}
