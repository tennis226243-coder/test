from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.data.providers.sample import SampleProvider
from app.db.session import Database
from app.main import create_app
from app.services.context import AppContext
from app.services.refresh import start_refresh

FIXED = "2026-12-08T10:30:00+09:00"


_created: list[AppContext] = []


@pytest.fixture(autouse=True)
def _cleanup():
    """テストの後、裏で動いている更新・バックテストの終了を待ってから接続を閉じる。"""
    import threading
    before = set(threading.enumerate())
    yield
    for t in set(threading.enumerate()) - before:
        t.join(timeout=60)
    while _created:
        _created.pop().db.engine.dispose()


# TEST_DATABASE_URL を指定すると PostgreSQL などでテストできる（テストごとに全テーブルを作り直す）
TEST_DB = os.environ.get("TEST_DATABASE_URL")


def make_ctx(tmp_path, sources=None, refresh: bool = True, **kw) -> AppContext:
    url = kw.pop("database_url", None) or TEST_DB or f"sqlite:///{tmp_path}/t.db"
    cfg = Config(database_url=url, anthropic_api_key=None,
                 scheduler_enabled=False, fixed_now=kw.pop("fixed_now", FIXED), vapid_public_key=None,
                 vapid_private_key=None,
                 free_keys_file=kw.pop("free_keys_file", f"{tmp_path}/free_keys.json"), **kw)
    db = Database(cfg.database_url)
    if TEST_DB and url == TEST_DB:
        from app.db.models import Base
        db.engine.dispose()
        Base.metadata.drop_all(db.engine)
    db.create_all()
    ctx = AppContext(cfg, db, sources or [SampleProvider()])
    _created.append(ctx)
    if refresh:
        refresh_now(ctx)
    return ctx


def refresh_now(ctx: AppContext) -> dict:
    """テスト用：株価データ更新を同期で実行する（手動更新の間隔制限は受けない）。"""
    return start_refresh(ctx, "auto", ctx.now(), background=False)


@pytest.fixture
def ctx(tmp_path):
    return make_ctx(tmp_path)


@pytest.fixture
def client(ctx):
    with TestClient(create_app(ctx)) as c:
        yield c
