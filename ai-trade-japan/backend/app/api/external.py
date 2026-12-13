"""API を使わない株価の受け取り：CSV の手動取り込みと、MARKETSPEED II RSS の中継（利用者の PC から送信）。

受け取った値は検査してから保存し、次の「株価データ更新」で提供元 csv / rss として使われる
（サーバーの DATA_SOURCES に csv / rss を入れたとき）。自動発注はしない。
"""
from __future__ import annotations

import base64
import binascii
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_ctx, get_db, require_token
from app.data.external import (
    INDEX_CODES, Parsed, delete_code, normalize_code, parse_csv, parse_datetime, rows_to_bars, save_bars,
    upsert_stock,
)
from app.data.market import JST
from app.db.models import ExternalBar, ExternalQuote, ExternalStock
from app.services.context import AppContext

router = APIRouter()
MUT = [Depends(require_token)]
log = logging.getLogger(__name__)

MAX_CSV_BYTES = 10 * 1024 * 1024
MAX_PUSH_BARS = 50_000
BRIDGE_DIR = Path(__file__).resolve().parents[3] / "bridge"


def _reasons(p: Parsed) -> list[dict]:
    return [{"reason": r, "count": n, "first_row": p.examples.get(r)} for r, n in p.rejected.most_common(10)]


def _enabled(ctx: AppContext, name: str) -> bool:
    return any(s.name == name for s in ctx.sources)


# ---- CSV の取り込み ----
class CsvIn(BaseModel):
    filename: str = Field("", max_length=200)
    content_b64: str = Field(..., min_length=1, max_length=MAX_CSV_BYTES * 4 // 3 + 8)
    tf: Literal["1d", "1m"]
    time_basis: Literal["start", "end"] | None = None  # 1分足の時刻が足の開始か終了か（1分足では必須）
    code: str | None = Field(None, max_length=10)  # ファイルに銘柄コードの列がないとき
    name: str | None = Field(None, max_length=100)
    market: Literal["プライム", "スタンダード", "グロース", "不明"] | None = None
    topix100: bool | None = None


@router.post("/import/csv", dependencies=MUT)
def import_csv(body: CsvIn, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    if body.tf == "1m" and body.time_basis is None:
        raise HTTPException(422, "1分足では、時刻が足の「開始」か「終了」かを選んでください")
    code = None
    if body.code:
        code = normalize_code(body.code)
        if code is None:
            raise HTTPException(422, "銘柄コードの形式が正しくありません（例 7203、指数は N225 / TOPIX）")
    try:
        raw = base64.b64decode(body.content_b64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "ファイルを読み取れませんでした") from None
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(413, "ファイルが大きすぎます（10MB まで）")
    now = ctx.now()
    try:
        p = parse_csv(raw, body.tf, now, code, body.time_basis or "start")
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    if not p.bars:
        return {"saved": 0, "updated": 0, "codes": [], "rejected": _reasons(p),
                "message": "取り込める行がありませんでした。理由を確認してください"}
    saved = updated = 0
    for c, bars in p.bars.items():
        n, u = save_bars(db, "csv", c, body.tf, bars, now)
        saved, updated = saved + n, updated + u
        if c not in INDEX_CODES:
            upsert_stock(db, "csv", c, now, name=body.name if code == c else p.names.get(c), market=body.market,
                         topix100=body.topix100, filename=body.filename)
    db.commit()
    ranges = {c: {"from": b[0].t.isoformat(), "to": b[-1].t.isoformat(), "rows": len(b)} for c, b in p.bars.items()}
    note = "" if _enabled(ctx, "csv") else "（サーバーの DATA_SOURCES に csv が入っていないため、判定にはまだ使われません）"
    return {"saved": saved, "updated": updated, "codes": sorted(p.bars), "ranges": ranges, "rejected": _reasons(p),
            "message": f"{len(p.bars)}銘柄・{p.total}行を取り込みました（新規 {saved}・更新 {updated}）{note}"}


def _summary(db: Session, source: str) -> list[dict]:
    rows = db.execute(
        select(ExternalBar.code, ExternalBar.tf, func.count(), func.min(ExternalBar.t), func.max(ExternalBar.t),
               func.max(ExternalBar.received_at))
        .where(ExternalBar.source == source).group_by(ExternalBar.code, ExternalBar.tf)).all()
    from app.data.providers.external import KNOWN_NAMES
    names = {s.code: s.name for s in db.scalars(select(ExternalStock).where(ExternalStock.source == source)) if s.name}
    names = {**KNOWN_NAMES, **names}

    def iso(t):
        if t is None:
            return None
        t = t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t
        return t.astimezone(JST).isoformat()

    out: dict[str, dict] = {}
    for code, tf, n, lo, hi, rec in rows:
        d = out.setdefault(code, {"code": code, "name": names.get(code, ""), "daily": None, "minute": None,
                                  "received_at": None})
        d["daily" if tf == "1d" else "minute"] = {"rows": n, "from": iso(lo), "to": iso(hi)}
        d["received_at"] = max(filter(None, [d["received_at"], iso(rec)]), default=None)
    return sorted(out.values(), key=lambda x: x["code"])


@router.get("/import/summary")
def import_summary(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    return {"enabled": _enabled(ctx, "csv"), "stocks": _summary(db, "csv")}


@router.delete("/import/csv/{code}", dependencies=MUT)
def delete_import(code: str, db: Session = Depends(get_db)):
    c = normalize_code(code)
    if c is None:
        raise HTTPException(404, "その銘柄の取り込みデータはありません")
    n = delete_code(db, "csv", c)
    db.commit()
    return {"deleted": n}


# ---- MARKETSPEED II RSS の中継 ----
def bridge_auth(request: Request, ctx: AppContext = Depends(get_ctx),
                authorization: str | None = Header(default=None)) -> None:
    """合言葉があれば必須。合言葉がないサーバーでは、同じ PC からの送信だけを受け付ける。"""
    if ctx.cfg.access_token:
        require_token(ctx, authorization)
        return
    host = request.client.host if request.client else ""
    # フロントエンド（Next.js）の /api 転送を通った要求は、送信元が 127.0.0.1 に見えるため「同じ PC」とはみなさない
    forwarded = any(h in request.headers for h in ("x-forwarded-for", "x-forwarded-host", "forwarded", "x-real-ip"))
    if forwarded or host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "中継を別の PC から送るには、サーバーに合言葉（APP_ACCESS_TOKEN）を設定してください")


class PushBar(BaseModel):
    code: str = Field(..., max_length=12)
    tf: Literal["1m", "1d"]
    t: str = Field(..., max_length=32)  # 足の開始時刻（日本時間。例 2026-12-08T10:31:00）
    o: float
    h: float
    l: float  # noqa: E741
    c: float
    v: float
    va: float | None = None


class PushQuote(BaseModel):
    code: str = Field(..., max_length=12)
    price: float
    prev_close: float | None = None
    bid: float | None = None
    ask: float | None = None
    as_of: str = Field(..., max_length=32)  # 値の時刻（日本時間）


class PushStock(BaseModel):
    code: str = Field(..., max_length=12)
    name: str = Field("", max_length=100)


class PushIn(BaseModel):
    bars: list[PushBar] = Field(default_factory=list, max_length=MAX_PUSH_BARS)
    quotes: list[PushQuote] = Field(default_factory=list, max_length=5000)
    stocks: list[PushStock] = Field(default_factory=list, max_length=5000)


@router.post("/bridge/push", dependencies=[Depends(bridge_auth)])
def bridge_push(body: PushIn, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    if not _enabled(ctx, "rss"):
        raise HTTPException(409, "サーバーの DATA_SOURCES に rss が入っていないため、中継を受け付けていません")
    now = ctx.now()
    header = ["コード", "日時", "始値", "高値", "安値", "終値", "出来高", "売買代金"]
    result = {"saved": 0, "updated": 0, "quotes": 0, "rejected": []}
    rejected: list[dict] = []
    for tf in ("1m", "1d"):
        rows = [header] + [[b.code, b.t, b.o, b.h, b.l, b.c, b.v, b.va] for b in body.bars if b.tf == tf]
        if len(rows) == 1:
            continue
        p = rows_to_bars(rows, tf, now, None, "start", first_row=0)  # type: ignore[arg-type]
        for c, bars in p.bars.items():
            n, u = save_bars(db, "rss", c, tf, bars, now)  # type: ignore[arg-type]
            result["saved"] += n
            result["updated"] += u
        rejected += [{**r, "tf": tf} for r in _reasons(p)]
    qrej = 0
    for q in body.quotes:
        code = normalize_code(q.code)
        d, t = parse_datetime(q.as_of)
        if code is None or d is None or t is None or q.price <= 0:
            qrej += 1
            continue
        as_of = datetime.combine(d, t, JST)
        if as_of > now + timedelta(seconds=60) or (q.bid and q.ask and q.ask < q.bid):
            qrej += 1
            continue
        row = db.scalar(select(ExternalQuote).where(ExternalQuote.source == "rss", ExternalQuote.code == code))
        if row is None:
            row = ExternalQuote(source="rss", code=code)
            db.add(row)
        row.price, row.prev_close, row.bid, row.ask = q.price, q.prev_close, q.bid, q.ask
        row.as_of, row.received_at = as_of.astimezone(timezone.utc), now.astimezone(timezone.utc)
        result["quotes"] += 1
    if qrej:
        rejected.append({"reason": "現在値・気配の値または時刻が正しくない", "count": qrej, "first_row": None})
    for s in body.stocks:
        code = normalize_code(s.code)
        if code and code not in INDEX_CODES:
            upsert_stock(db, "rss", code, now, name=s.name or None)
    db.commit()
    result["rejected"] = rejected
    return result


@router.get("/bridge/status")
def bridge_status(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    src = next((s for s in ctx.sources if s.name == "rss"), None)
    st = src.status(ctx.now()) if src else None
    return {"enabled": src is not None, "auth_required": bool(ctx.cfg.access_token),
            "state": st.state if st else "none", "message": st.message if st else "rss は使われていません",
            "last_received": st.as_of.isoformat() if st and st.as_of else None, "stocks": _summary(db, "rss")}


@router.get("/bridge/files/{name}", response_class=PlainTextResponse)
def bridge_file(name: str):
    """利用者の PC に置く中継プログラムと設定の見本を配る（秘密情報は含まない）。"""
    if name not in ("rss_bridge.py", "rss_bridge.example.ini"):
        raise HTTPException(404, "見つかりません")
    path = BRIDGE_DIR / name
    if not path.exists():
        raise HTTPException(404, "見つかりません")
    return PlainTextResponse(path.read_text(encoding="utf-8"), headers={
        "Content-Disposition": f'attachment; filename="{name}"'})
