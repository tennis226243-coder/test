"""自動更新：設定で自動更新（30秒・60秒・5分）が選ばれているとき、ザラ場中だけ株価データを更新する。

初期設定は手動更新のみ。更新の後に AI 銘柄選定と通知（app.services.signals）が実行される。
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.data.market import market_phase
from app.db.models import DataRefreshRun
from app.db.repo import aware, get_settings
from app.services.context import AppContext
from app.services.refresh import RefreshBusy, RefreshTooSoon, start_refresh

log = logging.getLogger(__name__)
TICK_SEC = 5


def due(ctx: AppContext, now: datetime) -> bool:
    """自動更新を実行すべきか。"""
    if market_phase(now) != "open":
        return False
    with ctx.db.SessionLocal() as db:
        interval = get_settings(db).refresh_interval_sec
        if not interval:
            return False
        floor = max((s.capabilities.min_refresh_interval_sec for s in ctx.sources), default=30)
        if interval < floor:  # 設定後に提供元が変わった場合も、提供元の制限を守る
            return False
        last = db.scalar(select(DataRefreshRun).order_by(DataRefreshRun.id.desc()).limit(1))
    if last is None:
        return True
    if last.status == "running":
        return False
    ref = aware(last.finished_at or last.started_at)
    return (datetime.now(timezone.utc) - ref).total_seconds() >= interval


async def refresh_loop(ctx: AppContext) -> None:
    while True:
        try:
            now = ctx.now()
            if await asyncio.to_thread(due, ctx, now):
                await asyncio.to_thread(start_refresh, ctx, "auto", now, False)
        except (RefreshBusy, RefreshTooSoon):
            pass
        except Exception:  # 自動更新の失敗でループを止めない（記録は残す）
            log.exception("自動更新に失敗しました")
        await asyncio.sleep(TICK_SEC)
