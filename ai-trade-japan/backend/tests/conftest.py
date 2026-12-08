from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.data.providers.sample import SampleProvider
from app.db.session import Database
from app.main import create_app
from app.services.context import AppContext

FIXED = "2026-12-08T10:30:00+09:00"


def make_ctx(tmp_path, **kw) -> AppContext:
    cfg = Config(database_url=f"sqlite:///{tmp_path}/t.db", anthropic_api_key=None, scheduler_enabled=False,
                 fixed_now=kw.pop("fixed_now", FIXED), vapid_public_key=None, vapid_private_key=None, **kw)
    db = Database(cfg.database_url)
    db.create_all()
    return AppContext(cfg, db, SampleProvider())


@pytest.fixture
def ctx(tmp_path):
    return make_ctx(tmp_path)


@pytest.fixture
def client(ctx):
    with TestClient(create_app(ctx)) as c:
        yield c
