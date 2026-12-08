"""設定・ウォッチリスト・取引記録・資産・通知・Web Push。"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_ctx, get_db, require_token
from app.core.features import load_features
from app.core.screening import analyze
from app.core.settings_model import Settings
from app.data.market import JST, latest_session_date
from app.data.providers.base import ProviderError
from app.db.models import Notification, PushSubscription, Signal, Trade, WatchlistItem
from app.db.repo import aware, get_settings, save_settings
from app.schemas import PushIn, PushOut, ReadIn, TradeClose, TradeIn, WatchIn
from app.services.context import AppContext
from app.services.notifications import to_dict as notice_dict

router = APIRouter()
MUT = [Depends(require_token)]


# ---- 設定 ----
@router.get("/settings")
def read_settings(db: Session = Depends(get_db)):
    return get_settings(db).model_dump()


@router.put("/settings", dependencies=MUT)
def write_settings(patch: dict = Body(...), ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    cur = get_settings(db).model_dump()
    if "notify" in patch and isinstance(patch["notify"], dict):
        patch = {**patch, "notify": {**cur["notify"], **patch["notify"]}}
    try:
        new = Settings.model_validate({**cur, **patch})
    except ValidationError as e:
        msgs = []
        for err in e.errors():
            loc = ".".join(str(x) for x in err["loc"])
            msgs.append(f"{loc}: {err['msg']}" if loc else err["msg"].removeprefix("Value error, "))
        raise HTTPException(422, "；".join(msgs)) from e
    floor = max((s.capabilities.min_refresh_interval_sec for s in ctx.sources), default=30)
    if new.refresh_interval_sec and new.refresh_interval_sec < floor:
        raise HTTPException(422, f"自動更新の間隔は、データ提供元の更新頻度・利用制限により{floor}秒以上にしてください")
    names = {s.name for s in ctx.sources}
    if any(n not in names for n in new.source_priority):
        raise HTTPException(422, "データ提供元の優先順位に、設定されていない提供元が含まれています")
    return save_settings(db, new).model_dump()


# ---- ウォッチリスト ----
@router.get("/watchlist")
def watchlist(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    settings = get_settings(db)
    now = ctx.now()
    session = latest_session_date(now)
    out = []
    try:
        catalog = ctx.catalog()
    except ProviderError:
        catalog = {}
    for item in db.scalars(select(WatchlistItem).order_by(WatchlistItem.created_at)).all():
        info = ctx.provider.stock(item.code)
        known = info or catalog.get(item.code)
        q = ctx.quality(item.code, now)
        row = {"code": item.code, "name": known.name if known else "（不明な銘柄）", "note": item.note,
               "price": None, "change_pct": None, "label": None, "direction": None, "score": None,
               "error": None, "data_state": q.state}
        if info and q.state in ("error", "invalid", "none", "insufficient"):
            row["error"] = q.message  # 古い価格を現在値として表示しない
        elif info is None:
            row["error"] = "まだ株価データを取得していません（「株価データ更新」で取得します）"
        else:
            try:
                quote = ctx.provider.quote(item.code, now)
                row["price"] = quote.price
                row["change_pct"] = (round((quote.price / quote.prev_close - 1) * 100, 2)
                                     if quote.prev_close else None)
                f = load_features(ctx.provider, info, session, now) if q.usable_for_intraday else None
                if f:
                    a = analyze(f, settings, settings.mode)
                    if q.state == "stale":
                        a.blocked_by_data = ["データが古い"]
                    row.update(label=a.label, direction=a.best.direction, score=a.best.score)
            except ProviderError as e:
                row["error"] = str(e)
        out.append(row)
    return out


@router.post("/watchlist", dependencies=MUT, status_code=201)
def add_watch(body: WatchIn, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    try:
        known = body.code in ctx.catalog()
    except ProviderError as e:
        raise HTTPException(503, f"銘柄一覧を取得できません：{e}") from e
    if not known:
        raise HTTPException(404, "その銘柄コードは見つかりません")
    if db.scalar(select(func.count(WatchlistItem.id))) >= 30:
        raise HTTPException(409, "ウォッチリストは30銘柄までです")
    db.add(WatchlistItem(code=body.code, note=body.note))
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(409, "すでに登録されています") from e
    return {"code": body.code}


@router.delete("/watchlist/{code}", dependencies=MUT, status_code=204)
def remove_watch(code: str, db: Session = Depends(get_db)):
    item = db.scalar(select(WatchlistItem).where(WatchlistItem.code == code))
    if item is None:
        raise HTTPException(404, "登録されていません")
    db.delete(item)
    db.commit()


# ---- 取引記録（自動発注はしない。利用者が実際に行った売買を記録する） ----
def trade_dict(t: Trade, price: float | None = None) -> dict:
    sign = 1 if t.direction == "buy" else -1
    unreal = sign * (price - t.entry_price) * t.shares if price is not None and t.closed_at is None else None
    return {
        "id": t.id, "code": t.code, "name": t.name, "direction": t.direction, "mode": t.mode,
        "signal_id": t.signal_id, "entry_price": t.entry_price, "exit_price": t.exit_price,
        "shares": t.shares, "fee": t.fee, "opened_at": aware(t.opened_at).isoformat(),
        "closed_at": aware(t.closed_at).isoformat() if t.closed_at else None,
        "planned_entry_low": t.planned_entry_low, "planned_entry_high": t.planned_entry_high,
        "planned_tp": t.planned_tp, "planned_sl": t.planned_sl, "exit_reason": t.exit_reason,
        "pnl": t.pnl, "note": t.note, "current_price": price,
        "unrealized": round(unreal) if unreal is not None else None,
    }


@router.get("/trades")
def trades(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    now = ctx.now()
    out = []
    for t in db.scalars(select(Trade).order_by(Trade.opened_at.desc())).all():
        price = None
        if t.closed_at is None:
            if ctx.quality(t.code, now).state in ("error", "invalid", "none", "insufficient"):
                continue  # 取得に失敗した銘柄の古い価格で含み損益を計算しない
            try:
                price = ctx.provider.quote(t.code, now).price
            except (ProviderError, KeyError):
                price = None
        out.append(trade_dict(t, price))
    return out


@router.post("/trades", dependencies=MUT, status_code=201)
def add_trade(body: TradeIn, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    info = ctx.provider.stock(body.code)
    if info is None:
        raise HTTPException(404, "その銘柄コードは見つかりません")
    if body.direction == "sell" and not info.shortable:
        raise HTTPException(422, "この銘柄は貸借銘柄ではないため、空売りを記録できません")
    settings = get_settings(db)
    triggers, score = [], None
    if body.signal_id is not None:
        sig = db.get(Signal, body.signal_id)
        if sig is None or sig.code != body.code:
            raise HTTPException(422, "シグナルが見つかりません")
        triggers, score = sig.payload.get("triggers", []), sig.score
        sig.status = "entered"
    t = Trade(code=body.code, name=info.name, direction=body.direction, mode=body.mode or settings.mode,
              signal_id=body.signal_id, entry_price=body.entry_price, shares=body.shares,
              opened_at=(body.opened_at or ctx.now()).astimezone(timezone.utc),  # DB には UTC で保存
              planned_entry_low=body.planned_entry_low, planned_entry_high=body.planned_entry_high,
              planned_tp=body.planned_tp, planned_sl=body.planned_sl, note=body.note,
              triggers=triggers, score=score)
    db.add(t)
    db.commit()
    return trade_dict(t)


@router.patch("/trades/{trade_id}/close", dependencies=MUT)
def close_trade(trade_id: int, body: TradeClose, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    t = db.get(Trade, trade_id)
    if t is None:
        raise HTTPException(404, "取引が見つかりません")
    if t.closed_at is not None:
        raise HTTPException(409, "すでに決済済みです")
    closed_at = (body.closed_at or ctx.now()).astimezone(timezone.utc)
    if closed_at < aware(t.opened_at):
        raise HTTPException(422, "決済日時はエントリー日時より後にしてください")
    s = get_settings(db)
    fee = body.fee if body.fee is not None else \
        2 * s.fee_per_order_yen + (t.entry_price + body.exit_price) * t.shares * s.fee_rate_pct / 100
    sign = 1 if t.direction == "buy" else -1
    t.exit_price, t.closed_at, t.exit_reason, t.fee = body.exit_price, closed_at, body.exit_reason, fee
    t.pnl = round(sign * (body.exit_price - t.entry_price) * t.shares - fee)
    db.commit()
    return trade_dict(t)


@router.delete("/trades/{trade_id}", dependencies=MUT, status_code=204)
def delete_trade(trade_id: int, db: Session = Depends(get_db)):
    t = db.get(Trade, trade_id)
    if t is None:
        raise HTTPException(404, "取引が見つかりません")
    db.delete(t)
    db.commit()


@router.get("/portfolio/summary")
def portfolio(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    settings = get_settings(db)
    now = ctx.now()
    rows = db.scalars(select(Trade)).all()
    closed = [t for t in rows if t.closed_at is not None]
    today = [t for t in closed if aware(t.closed_at).date() == now.date()]
    unreal = 0.0
    for t in rows:
        if t.closed_at is None:
            if ctx.quality(t.code, now).state in ("error", "invalid", "none", "insufficient"):
                continue  # 取得に失敗した銘柄の古い価格で含み損益を計算しない
            try:
                p = ctx.provider.quote(t.code, now).price
                unreal += (1 if t.direction == "buy" else -1) * (p - t.entry_price) * t.shares
            except (ProviderError, KeyError):
                pass
    wins = [t for t in closed if (t.pnl or 0) > 0]
    total = sum(t.pnl or 0 for t in closed)
    return {
        "capital": settings.capital, "equity": round(settings.capital + total + unreal),
        "realized_total": round(total), "today_realized": round(sum(t.pnl or 0 for t in today)),
        "unrealized": round(unreal), "trades_closed": len(closed), "wins": len(wins),
        "win_rate": round(len(wins) / len(closed) * 100, 1) if closed else None,
        "risk": ctx.risk(settings, now).to_dict(), "as_of": now.isoformat(),
    }


# ---- 通知 ----
@router.get("/notifications")
def notifications(limit: int = 50, db: Session = Depends(get_db)):
    limit = max(1, min(limit, 200))
    rows = db.scalars(select(Notification).order_by(Notification.created_at.desc(), Notification.id.desc())
                      .limit(limit)).all()
    unread = db.scalar(select(func.count(Notification.id)).where(Notification.read.is_(False)))
    return {"items": [notice_dict(n) for n in rows], "unread": unread}


@router.post("/notifications/read", dependencies=MUT)
def mark_read(body: ReadIn, db: Session = Depends(get_db)):
    q = update(Notification).values(read=True)
    if not body.all:
        if not body.ids:
            return {"updated": 0}
        q = q.where(Notification.id.in_(body.ids))
    r = db.execute(q)
    db.commit()
    return {"updated": r.rowcount}


# ---- Web Push ----
@router.get("/push/public-key")
def push_key(ctx: AppContext = Depends(get_ctx)):
    return {"enabled": ctx.push.enabled, "public_key": ctx.cfg.vapid_public_key if ctx.push.enabled else None}


@router.post("/push/subscribe", dependencies=MUT, status_code=201)
def subscribe(body: PushIn, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    if not ctx.push.enabled:
        raise HTTPException(409, "サーバーに Web Push の鍵（VAPID）が設定されていません")
    row = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if row is None:
        db.add(PushSubscription(endpoint=body.endpoint, p256dh=body.keys.p256dh, auth=body.keys.auth))
    else:
        row.p256dh, row.auth = body.keys.p256dh, body.keys.auth
    db.commit()
    return {"ok": True}


@router.post("/push/unsubscribe", dependencies=MUT)
def unsubscribe(body: PushOut, db: Session = Depends(get_db)):
    row = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if row is not None:
        db.delete(row)
        db.commit()
    return {"ok": True, "removed": row is not None}


@router.post("/push/test", dependencies=MUT)
def push_test(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    if not ctx.push.enabled:
        raise HTTPException(409, "サーバーに Web Push の鍵（VAPID）が設定されていません")
    n = Notification(dedupe_key=f"test:{datetime.now(JST).isoformat()}", type="test", code=None,
                     title="テスト通知", body="AI TRADE JAPAN からのテスト通知です")
    db.add(n)
    db.commit()
    return {"sent": ctx.push.send(db, [n])}
