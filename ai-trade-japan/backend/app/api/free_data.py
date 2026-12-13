"""無料データ（FRED・e-Stat・EDINET）：キーの登録と取得の実行。

キーの値は応答に含めない（設定済みかどうかだけ）。取得は研究用のデータで、本番の売買ロジックは変更しない。
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_ctx, get_db, require_token
from app.db.models import WatchlistItem
from app.research.keystore import KEYS, KeyStore
from app.research.pit import data_catalog
from app.research.sources import parse_estat_tables
from app.services.context import AppContext

router = APIRouter()
MUT = [Depends(require_token)]
log = logging.getLogger(__name__)

COOLDOWN_SEC = 600  # 提供元に負荷をかけないため、取得は10分に1回まで
START = date(2015, 1, 1)
SYNC = False  # テスト用：取得を同期で実行する

SOURCES = [
    {"key": "FRED_API_KEY", "name": "FRED（米セントルイス連銀）", "gets": "米国の金利・CPI・雇用・原油・為替・銅、日本の長期金利",
     "signup": "https://fredaccount.stlouisfed.org/apikeys", "terms": "https://fred.stlouisfed.org/docs/api/terms_of_use.html"},
    {"key": "ESTAT_APP_ID", "name": "e-Stat（政府統計の総合窓口）", "gets": "日本の CPI・鉱工業生産・雇用など（統計表の指定が必要）",
     "signup": "https://www.e-stat.go.jp/mypage/user/preregister", "terms": "https://www.e-stat.go.jp/api/agreement/"},
    {"key": "EDINET_API_KEY", "name": "EDINET（金融庁）", "gets": "有価証券報告書・四半期報告書・臨時報告書の提出日時",
     "signup": "https://api.edinet-fsa.go.jp/api/auth/index.aspx?mode=1", "terms": None},
]


class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running = False
        self.started_mono: float | None = None
        self.started_at: str | None = None
        self.finished_at: str | None = None
        self.results: list[dict] = []
        self.error: str | None = None


def _state(ctx: AppContext) -> _State:
    st = getattr(ctx, "_free_data_state", None)
    if st is None:
        st = _State()
        ctx._free_data_state = st  # type: ignore[attr-defined]
    return st


def _store(ctx: AppContext) -> KeyStore:
    return KeyStore(ctx.cfg.free_keys_file)


def _status(ctx: AppContext, db: Session) -> dict:
    ks, st = _store(ctx), _state(ctx)
    wait = 0
    if st.started_mono is not None:
        wait = max(0, int(COOLDOWN_SEC - (time.monotonic() - st.started_mono)))
    cat = {d.key: d.__dict__ for d in data_catalog(db, ctx.is_sample) if d.key in ("macro", "company")}
    return {
        "keys": [{"name": k.name, "label": k.label, "secret": k.secret, "where": ks.where(k.name),
                  "value": ks.public_value(k.name)} for k in KEYS.values()],
        "sources": SOURCES,
        "fetch": {"running": st.running, "started_at": st.started_at, "finished_at": st.finished_at,
                  "results": st.results, "error": st.error, "wait_sec": 0 if st.running else wait},
        "catalog": cat,
    }


@router.get("/free-data")
def status(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    return _status(ctx, db)


class KeyIn(BaseModel):
    value: str = Field(..., min_length=1, max_length=1000)


@router.put("/free-data/keys/{name}", dependencies=MUT)
def set_key(name: str, body: KeyIn, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    if name not in KEYS:
        raise HTTPException(404, "その項目はありません")
    if name == "ESTAT_TABLES":
        try:
            parse_estat_tables(body.value)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
    try:
        _store(ctx).set(name, body.value)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    log.info("無料データの設定を保存しました：%s", name)  # 値は出さない
    return _status(ctx, db)


@router.delete("/free-data/keys/{name}", dependencies=MUT)
def delete_key(name: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    if name not in KEYS:
        raise HTTPException(404, "その項目はありません")
    _store(ctx).delete(name)
    return _status(ctx, db)


def _codes(ctx: AppContext, db: Session) -> set[str]:
    return set(ctx.cfg.universe_codes) | set(db.scalars(select(WatchlistItem.code)).all())


def _run(ctx: AppContext) -> None:
    from app.research.sources import fetch_all
    st, ks = _state(ctx), _store(ctx)
    try:
        with ctx.db.SessionLocal() as db:
            today = ctx.now().date()
            res = fetch_all(db, _codes(ctx, db), START, today, keys=ks.get)
        st.results = [r.to_dict() for r in res]
    except Exception:  # 失敗を画面に出す（キーを含めない）
        log.exception("無料データの取得に失敗")
        st.error = "取得の途中でエラーが起きました。時間をおいてやり直してください"
    finally:
        st.finished_at = datetime.now().astimezone().isoformat()
        st.running = False


@router.post("/free-data/fetch", dependencies=MUT, status_code=202)
def start_fetch(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    st = _state(ctx)
    with st.lock:
        if st.running:
            raise HTTPException(409, "取得中です。終わるまでお待ちください")
        if st.started_mono is not None and time.monotonic() - st.started_mono < COOLDOWN_SEC:
            wait = int(COOLDOWN_SEC - (time.monotonic() - st.started_mono)) + 1
            raise HTTPException(429, f"提供元に負荷をかけないため、次の取得は約{(wait + 59) // 60}分後にできます")
        st.running, st.error, st.results = True, None, []
        st.started_mono = time.monotonic()
        st.started_at, st.finished_at = datetime.now().astimezone().isoformat(), None
    if SYNC:
        _run(ctx)
    else:
        threading.Thread(target=_run, args=(ctx,), daemon=True).start()
    return _status(ctx, db)
