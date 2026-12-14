from __future__ import annotations

import asyncio
import hmac

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()


@router.websocket("/ws/stream")
async def stream(ws: WebSocket):
    ctx = ws.app.state.ctx
    if ctx.cfg.access_token:  # ブラウザの WebSocket は独自ヘッダーを送れないため、最初のメッセージで照合
        await ws.accept()
        try:
            msg = await asyncio.wait_for(ws.receive_json(), timeout=10)
        except (asyncio.TimeoutError, WebSocketDisconnect, ValueError):
            await ws.close(code=4401)
            return
        token = str(msg.get("token", "")) if isinstance(msg, dict) else ""
        if not hmac.compare_digest(token.encode(), ctx.cfg.access_token.encode()):
            await ws.close(code=4401)
            return
        ctx.hub._clients.add(ws)
    else:
        await ctx.hub.connect(ws)
    try:
        await ws.send_json({"type": "hello", "status": ctx.data_status().state})
        while True:
            await ws.receive_text()  # 接続維持（クライアントからの ping）
    except WebSocketDisconnect:
        ctx.hub.disconnect(ws)
