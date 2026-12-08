"""ザラ場中に一定間隔でシグナル走査を行う。"""
from __future__ import annotations

import asyncio
import logging

from app.data.market import market_phase
from app.services.context import AppContext
from app.services.signals import run_scan

log = logging.getLogger(__name__)


async def scan_loop(ctx: AppContext) -> None:
    while True:
        try:
            now = ctx.now()
            if market_phase(now) == "open":
                await asyncio.to_thread(run_scan, ctx, now)
                await ctx.hub.broadcast({"type": "tick", "status": ctx.data_status(now).state,
                                         "at": now.isoformat()})
        except Exception:  # 走査の失敗でループを止めない
            log.exception("定期走査に失敗しました")
        await asyncio.sleep(ctx.cfg.scan_interval_sec)
