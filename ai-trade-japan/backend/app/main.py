"""AI TRADE JAPAN バックエンド。起動: uvicorn app.asgi:app"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import jobs, market, user, ws
from app.config import Config, load_config
from app.data.providers.base import ProviderError
from app.data.providers.registry import make_provider
from app.db.session import Database
from app.services.context import AppContext
from app.services.scheduler import scan_loop

logging.basicConfig(level=logging.INFO)


def create_app(ctx: AppContext | None = None, cfg: Config | None = None) -> FastAPI:
    cfg = cfg or (ctx.cfg if ctx else load_config())
    if ctx is None:
        db = Database(cfg.database_url)
        db.create_all()
        ctx = AppContext(cfg, db, make_provider(cfg))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ctx.hub.loop = asyncio.get_running_loop()
        task = asyncio.create_task(scan_loop(ctx)) if cfg.scheduler_enabled else None
        yield
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="AI TRADE JAPAN", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.ctx = ctx
    app.add_middleware(CORSMiddleware, allow_origins=cfg.cors_origins, allow_methods=["*"],
                       allow_headers=["Authorization", "Content-Type"])

    @app.exception_handler(ProviderError)
    async def _provider_error(_: Request, exc: ProviderError):
        return JSONResponse(status_code=503, content={"detail": f"株価データを取得できません：{exc}"})

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        msgs = []
        for e in exc.errors():
            loc = ".".join(str(x) for x in e["loc"] if x != "body")
            msgs.append(f"{loc}: {e['msg'].removeprefix('Value error, ')}" if loc else e["msg"])
        return JSONResponse(status_code=422, content={"detail": "入力内容を確認してください（" + "；".join(msgs) + "）"})

    @app.middleware("http")
    async def _headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/api/") and request.method == "GET":
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    for r in (market.router, user.router, jobs.router):
        app.include_router(r, prefix="/api")
    app.include_router(ws.router)
    return app
