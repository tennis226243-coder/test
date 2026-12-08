from __future__ import annotations

import hmac
from collections.abc import Iterator

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.services.context import AppContext


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def get_db(ctx: AppContext = Depends(get_ctx)) -> Iterator[Session]:
    yield from ctx.db.session()


def require_token(ctx: AppContext = Depends(get_ctx), authorization: str | None = Header(default=None)) -> None:
    """APP_ACCESS_TOKEN が設定されているとき、変更系の操作に合言葉を求める。"""
    expected = ctx.cfg.access_token
    if not expected:
        return
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(401, "合言葉（アクセス用トークン）が正しくありません。設定画面で入力してください")
