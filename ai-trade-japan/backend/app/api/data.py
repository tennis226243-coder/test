"""株価データの更新と、データ提供元・データ状態の確認。"""
from __future__ import annotations

from collections import Counter
from datetime import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_ctx, get_db, require_token
from app.data.market import JST
from app.data.providers.public import links_for
from app.data.quality import kind_of
from app.db.models import DataRefreshRun
from app.db.repo import get_settings
from app.schemas import CODE_RE
from app.services.context import AppContext
from app.data.providers.base import ProviderError
from app.services.refresh import (
    RefreshBusy, RefreshTooSoon, UnknownStock, fetch_single, run_dict, start_refresh,
)

router = APIRouter()
INTERVALS = (0, 30, 60, 300)


def refresh_options(ctx: AppContext) -> list[dict]:
    """自動更新の間隔の選択肢。提供元が許す間隔より短いものは選べない。"""
    floor = max((s.capabilities.min_refresh_interval_sec for s in ctx.sources), default=30)
    out = []
    for sec in INTERVALS:
        allowed = sec == 0 or sec >= floor
        label = "手動" if sec == 0 else (f"{sec}秒ごと" if sec < 60 else f"{sec // 60}分ごと")
        out.append({"value": sec, "label": label, "allowed": allowed,
                    "reason": None if allowed else f"データ提供元の更新頻度・利用制限により{floor}秒より短くできません"})
    return out


@router.post("/data/refresh", dependencies=[Depends(require_token)], status_code=202)
def refresh(ctx: AppContext = Depends(get_ctx)):
    try:
        return start_refresh(ctx, "manual", ctx.now(), background=True)
    except RefreshBusy as e:
        return JSONResponse(status_code=409, content={"detail": "株価データを更新中です。終わるまでお待ちください",
                                                      "run_id": e.run_id})
    except RefreshTooSoon as e:
        return JSONResponse(status_code=429, content={"detail": str(e), "wait_sec": e.wait_sec})


@router.get("/data/refresh/latest")
def latest_refresh(db: Session = Depends(get_db)):
    r = db.scalar(select(DataRefreshRun).order_by(DataRefreshRun.id.desc()).limit(1))
    return run_dict(r) if r else None


@router.get("/data/refresh/{run_id}")
def get_refresh(run_id: int, db: Session = Depends(get_db)):
    r = db.get(DataRefreshRun, run_id)
    if r is None:
        raise HTTPException(404, "更新の記録が見つかりません")
    return run_dict(r)


def source_kind(cap) -> str:
    """提供元の主なデータの種類（J-Quants の分足アドオンありなら「日次更新の分足」）。"""
    roles = cap.roles()
    return roles[0]["kind"] if roles else kind_of(cap.latency)


@router.get("/data/status")
def data_status(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    from app.api.market import status_dict
    now = ctx.now()
    settings = get_settings(db)
    qs = ctx.qualities(now)
    last = db.scalar(select(DataRefreshRun).order_by(DataRefreshRun.id.desc()).limit(1))
    return {
        "status": status_dict(ctx, now),
        "sources": [{"name": s.name, "label": s.label, "kind": source_kind(s.capabilities),
                     "capabilities": s.capabilities.to_dict()} for s in ctx.sources],
        "priority": settings.source_priority or [s.name for s in ctx.sources],
        "stocks": dict(Counter(q.state for q in qs.values())),
        "refresh": {"interval_sec": settings.refresh_interval_sec, "options": refresh_options(ctx)},
        "last_run": run_dict(last) if last else None,
        "sample": ctx.is_sample,
    }


@router.get("/data/stocks")
def data_stocks(ctx: AppContext = Depends(get_ctx)):
    now = ctx.now()
    out = []
    for code, sd in sorted(ctx.store.stocks.items()):
        q = ctx.quality(code, now)
        out.append({"code": code, "name": sd.info.name, **q.to_dict(), "sources_tried": sd.sources_tried})
    return out


@router.get("/stocks/{code}/links")
def stock_links(code: str):
    if not CODE_RE.match(code):
        raise HTTPException(422, "銘柄コードの形式が正しくありません")
    return {"code": code, "links": links_for(code),
            "note": "これらのサイトは自動取得していません。ブラウザで開いて確認してください。"}


PRICE_STATES = ("realtime", "delayed", "sample", "daily", "eod_minute")  # 価格を表示してよい状態


@router.post("/stocks/{code}/fetch", dependencies=[Depends(require_token)])
def fetch_stock_price(code: str, ctx: AppContext = Depends(get_ctx)):
    """入力された1銘柄の株価を取得する（リアルタイムとは限らない。データの種類と時刻を必ず返す）。"""
    code = code.strip().upper()
    if not CODE_RE.match(code):
        raise HTTPException(422, "銘柄コードの形式が正しくありません（例 7203）")
    now = ctx.now()
    try:
        sd = fetch_single(ctx, code, now)
    except UnknownStock:
        raise HTTPException(404, "銘柄が見つかりません（東証プライム・スタンダード・グロースの銘柄コードを入力してください）")
    except ProviderError as e:
        raise HTTPException(503, f"銘柄一覧を取得できません：{e}")
    except RefreshBusy:
        return JSONResponse(status_code=409, content={"detail": "株価データを更新中です。終わってからもう一度お試しください"})
    except RefreshTooSoon as e:
        return JSONResponse(status_code=429, content={"detail": str(e), "wait_sec": e.wait_sec})
    q = ctx.quality(code, now)
    price = None
    if q.state in PRICE_STATES and not q.from_previous:
        try:
            p = ctx.provider.quote(code, now)
            price = {"price": p.price, "prev_close": p.prev_close, "change": round(p.price - p.prev_close, 2),
                     "change_pct": round((p.price / p.prev_close - 1) * 100, 2) if p.prev_close else None,
                     "as_of": p.as_of.isoformat(), "target_date": p.as_of.astimezone(JST).date().isoformat(),
                     "basis": "終値" if q.state in ("daily", "eod_minute") or p.as_of.astimezone(JST).time() >= time(15, 30)
                     else "直近の約定（1分足の終値）"}
        except ProviderError:
            price = None
    return {"code": code, "name": sd.info.name, "market": sd.info.market, "quote": price,
            "data": q.to_dict(), "sources_tried": sd.sources_tried,
            "note": None if price else q.message}
