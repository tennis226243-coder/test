"""シグナル走査：候補の保存と、通知すべき出来事の判定。"""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.features import load_features
from app.data.market import latest_session_date
from app.data.providers.base import ProviderError
from app.db.models import Notification, Signal, Trade, WatchlistItem
from app.db.repo import get_settings
from app.services.context import AppContext
from app.services.notifications import NewNotice, save_notices
from app.services.notifications import to_dict as notice_dict

log = logging.getLogger(__name__)
DIR = {"buy": "買い", "sell": "売り"}


def _p(x: float) -> str:
    return f"{x:,.1f}" if x != int(x) else f"{x:,.0f}"


def detect(db: Session, ctx: AppContext, now: datetime) -> list[NewNotice]:
    settings = get_settings(db)
    mode = settings.mode
    day = latest_session_date(now).isoformat()
    result = ctx.screening(settings, mode, now)
    qualities = ctx.qualities(now)
    # 価格に基づく通知は、使えるデータ（リアルタイム・遅延・サンプル）の銘柄だけで行う
    usable = {c for c, q in qualities.items() if q.usable_for_intraday}
    delayed = {c for c, q in qualities.items() if q.state == "delayed"}
    notices: list[NewNotice] = []
    prices: dict[str, float] = {}
    feats = {}

    current = {(a.features.code, a.best.direction): a for a in result.candidates}
    for a in result.candidates + result.watch:
        prices[a.features.code] = a.features.price
        feats[a.features.code] = a.features

    # 候補の保存と「新しい候補」
    for (code, direction), a in current.items():
        p = a.best.plan
        row = db.scalar(select(Signal).where(Signal.trade_date == day, Signal.code == code,
                                             Signal.mode == mode, Signal.direction == direction))
        if row is None:
            row = Signal(trade_date=day, code=code, name=a.features.name, mode=mode, direction=direction,
                         score=a.best.score, label=a.label, entry_low=p.entry_low, entry_high=p.entry_high,
                         take_profit=p.take_profit, stop_loss=p.stop_loss, shares=p.shares,
                         payload={"triggers": a.best.triggers, "reasons": a.best.reasons[:4]})
            db.add(row)
            tag = "【遅延データ・参考】" if code in delayed else ""
            notices.append(NewNotice(f"{day}:{code}:{mode}:{direction}:new", "new_candidate", code,
                                     f"{tag}{DIR[direction]}候補：{a.features.name}（{code}）",
                                     f"{a.label}・AIスコア {a.best.score}点。エントリー {_p(p.entry_low)}〜"
                                     f"{_p(p.entry_high)}、利確 {_p(p.take_profit)}、損切 {_p(p.stop_loss)}"))
        elif row.status in ("active", "invalidated"):
            row.status = "active"
            row.score, row.label = a.best.score, a.label
            row.entry_low, row.entry_high = p.entry_low, p.entry_high
            row.take_profit, row.stop_loss, row.shares = p.take_profit, p.stop_loss, p.shares
    db.commit()

    # 有効なシグナルの到達判定・無効化
    actives = db.scalars(select(Signal).where(Signal.trade_date == day, Signal.mode == mode,
                                              Signal.status == "active")).all()
    for s in actives:
        if s.code not in usable or s.code in delayed:
            continue  # 古い・取得失敗・遅延のデータでは到達やエントリー条件の成立を判定しない
        price = prices.get(s.code)
        if price is None:
            try:
                price = ctx.provider.quote(s.code, now).price
            except (ProviderError, KeyError):
                continue
        up = s.direction == "buy"
        if (up and price >= s.take_profit) or (not up and price <= s.take_profit):
            s.status = "tp"
            notices.append(NewNotice(f"{day}:{s.code}:{mode}:{s.direction}:tp", "take_profit", s.code,
                                     f"利確価格に到達：{s.name}（{s.code}）",
                                     f"現在値 {_p(price)} が利確価格 {_p(s.take_profit)} に到達しました"))
        elif (up and price <= s.stop_loss) or (not up and price >= s.stop_loss):
            s.status = "sl"
            notices.append(NewNotice(f"{day}:{s.code}:{mode}:{s.direction}:sl", "stop_loss", s.code,
                                     f"損切価格に到達：{s.name}（{s.code}）",
                                     f"現在値 {_p(price)} が損切価格 {_p(s.stop_loss)} に到達しました"))
        elif (s.code, s.direction) not in current:
            s.status = "invalidated"
            notices.append(NewNotice(f"{day}:{s.code}:{mode}:{s.direction}:invalid", "signal_invalidated",
                                     s.code, f"シグナル無効化：{s.name}（{s.code}）",
                                     "条件を満たさなくなったため、候補から外れました"))
        elif s.entry_low <= price <= s.entry_high:
            notices.append(NewNotice(f"{day}:{s.code}:{mode}:{s.direction}:entry", "entry_ready", s.code,
                                     f"エントリー条件成立：{s.name}（{s.code}）",
                                     f"現在値 {_p(price)} がエントリー範囲 {_p(s.entry_low)}〜{_p(s.entry_high)} に"
                                     f"入りました（{DIR[s.direction]}）。発注はご自身で行ってください"))
    db.commit()

    # 保有中の取引（記録）の利確・損切到達
    for t in db.scalars(select(Trade).where(Trade.closed_at.is_(None))).all():
        if t.code not in usable:
            continue
        try:
            price = prices.get(t.code) or ctx.provider.quote(t.code, now).price
        except (ProviderError, KeyError):
            continue
        up = t.direction == "buy"
        if t.planned_tp and ((up and price >= t.planned_tp) or (not up and price <= t.planned_tp)):
            notices.append(NewNotice(f"trade:{t.id}:tp", "take_profit", t.code,
                                     f"{'【遅延データ】' if t.code in delayed else ''}保有中の利確価格に到達：{t.name}（{t.code}）",
                                     f"現在値 {_p(price)}／利確 {_p(t.planned_tp)}。決済はご自身で行ってください"))
        if t.planned_sl and ((up and price <= t.planned_sl) or (not up and price >= t.planned_sl)):
            notices.append(NewNotice(f"trade:{t.id}:sl", "stop_loss", t.code,
                                     f"{'【遅延データ】' if t.code in delayed else ''}保有中の損切価格に到達：{t.name}（{t.code}）",
                                     f"現在値 {_p(price)}／損切 {_p(t.planned_sl)}。決済はご自身で行ってください"))

    # 出来高急増・急騰急落（候補・様子見上位・ウォッチリスト）
    session = latest_session_date(now)
    for item in db.scalars(select(WatchlistItem)).all():
        if item.code in feats or item.code not in usable:
            continue
        info = ctx.provider.stock(item.code)
        if info is None:
            continue
        try:
            f = load_features(ctx.provider, info, session, now)
        except ProviderError:
            continue
        if f:
            feats[item.code] = f
    hour = now.strftime("%H")
    for code, f in feats.items():
        if f.m5_vol_ratio is not None and f.m5_vol_ratio >= settings.volume_surge_ratio:
            notices.append(NewNotice(f"{day}:{code}:volume:{hour}", "volume_surge", code,
                                     f"出来高急増：{f.name}（{code}）",
                                     f"5分足の出来高が過去の同じ時間帯の {f.m5_vol_ratio:.1f} 倍です"))
        if f.change_5min_pct is not None and abs(f.change_5min_pct) >= settings.spike_pct:
            word = "急騰" if f.change_5min_pct > 0 else "急落"
            notices.append(NewNotice(f"{day}:{code}:spike:{hour}", "price_spike", code,
                                     f"{word}：{f.name}（{code}）",
                                     f"5分間で {f.change_5min_pct:+.1f}%（現在値 {_p(f.price)}）"))
    return notices


def run_scan(ctx: AppContext, now: datetime | None = None) -> list[dict]:
    """走査して新しい通知を保存・送信し、保存した通知を返す。"""
    now = now or ctx.now()
    with ctx.db.SessionLocal() as db:
        settings = get_settings(db)
        try:
            notices = detect(db, ctx, now)
        except ProviderError as e:
            ctx.last_scan_error = str(e)
            log.warning("走査に失敗しました: %s", e)
            return []
        created: list[Notification] = save_notices(db, notices, settings.notify.model_dump())
        ctx.push.send(db, created)
        out = [notice_dict(n) for n in created]
    ctx.last_scan = now
    ctx.last_scan_error = None
    for n in out:
        ctx.hub.broadcast_threadsafe({"type": "notification", "data": n})
    return out
