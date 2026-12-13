"""相場情報・銘柄選定・売買分析。"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from typing import Literal

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_ctx, get_db, require_token
from app.core import indicators as ind
from app.core.daily import daily_summary
from app.core.features import load_features
from app.core.forecast import forecast as make_forecast
from app.core.screening import analyze, summary
from app.core.settings_model import Mode
from app.core.timeframes import TIMEFRAMES, resample
from app.data.market import JST, latest_session_date, market_phase, previous_trading_day
from app.data.providers.base import Bar, ProviderError
from app.db.models import AiExplanation
from app.db.repo import get_settings
from app.services.context import AppContext

router = APIRouter()


def status_dict(ctx: AppContext, now: datetime) -> dict:
    st = ctx.data_status(now)
    return {"state": st.state, "as_of": st.as_of.isoformat() if st.as_of else None,
            "provider": st.provider, "message": st.message, "phase": market_phase(now),
            "now": now.isoformat(), "sample": ctx.is_sample,
            "fetched_at": ctx.store.updated_at.isoformat() if ctx.store.updated_at else None}


@router.get("/health")
def health(ctx: AppContext = Depends(get_ctx)):
    return {"ok": True, "provider": ",".join(s.name for s in ctx.sources),
            "sources": [s.label for s in ctx.sources], "sample": ctx.is_sample, "llm": ctx.explainer.enabled,
            "push": ctx.push.enabled, "auth_required": bool(ctx.cfg.access_token)}


@router.get("/status")
def status(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    """画面上部のデータ状態表示用（軽量）。"""
    from sqlalchemy import func

    from app.db.models import Notification
    now = ctx.now()
    unread = db.scalar(select(func.count(Notification.id)).where(Notification.read.is_(False)))
    from app.db.models import DataRefreshRun
    last = db.scalar(select(DataRefreshRun).order_by(DataRefreshRun.id.desc()).limit(1))
    return {**status_dict(ctx, now), "unread": unread, "mode": get_settings(db).mode,
            "last_scan": ctx.last_scan.isoformat() if ctx.last_scan else None,
            "last_scan_error": ctx.last_scan_error,
            "refreshing": bool(last and last.status == "running"),
            "last_refresh": {"id": last.id, "status": last.status, "message": last.message,
                             "finished_at": last.finished_at.isoformat() if last and last.finished_at else None}
            if last else None}


@router.get("/market/overview")
def overview(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    now = ctx.now()
    session = latest_session_date(now)
    indices = []
    for code, name in (("N225", "日経平均株価"), ("TOPIX", "TOPIX")):
        try:
            bars = ctx.provider.index_intraday(code, session, now)
            daily = ctx.provider.index_daily(code, session, 120)
            if bars:
                prev = [b for b in daily if b.t.date() < session][-1].c
                price, kind = bars[-1].c, "intraday"
                spark = [b.c for b in resample(bars, 5)]
                as_of = (bars[-1].t + timedelta(minutes=1)).isoformat()
            elif len(daily) >= 2:  # 日足しかない提供元：直近の終値（当日の値動きではない）
                price, prev, kind = daily[-1].c, daily[-2].c, "daily_close"
                spark = [b.c for b in daily[-20:]]
                as_of = daily[-1].t.isoformat()
            else:
                raise ProviderError("寄り付き前です")
            indices.append({"code": code, "name": name, "price": price, "change": round(price - prev, 2),
                            "change_pct": round((price / prev - 1) * 100, 2), "spark": spark,
                            "as_of": as_of, "kind": kind, "error": None})
        except (ProviderError, KeyError, IndexError) as e:
            indices.append({"code": code, "name": name, "price": None, "change": None, "change_pct": None,
                            "spark": [], "as_of": None, "kind": None, "error": str(e) or "取得できません"})
    settings = get_settings(db)
    res = ctx.screening(settings, settings.mode, now)
    analyses = res.candidates + res.watch
    movers, up, down, turnover = [], 0, 0, 0.0
    qs = ctx.qualities(now)
    for info in ctx.provider.universe():
        if qs[info.code].state in ("error", "invalid", "none", "insufficient"):
            continue  # 取得に失敗した銘柄の古い価格は表示しない
        try:
            q = ctx.provider.quote(info.code, now)
        except (ProviderError, KeyError):
            continue
        chg = (q.price / q.prev_close - 1) * 100 if q.prev_close else 0.0
        up += chg > 0
        down += chg < 0
        movers.append({"code": info.code, "name": info.name, "price": q.price, "change_pct": round(chg, 2)})
    for a in analyses:
        turnover += a.features.turnover
    movers.sort(key=lambda m: m["change_pct"], reverse=True)
    return {
        "status": status_dict(ctx, now), "session": session.isoformat(), "mode": settings.mode,
        "indices": indices,
        "breadth": {"advancers": up, "decliners": down, "unchanged": len(movers) - up - down,
                    "universe": len(movers)},
        "gainers": movers[:3], "losers": list(reversed(movers[-3:])),
        "signals": [summary(a, i + 1) for i, a in enumerate(res.candidates)],
        "featured": [summary(a, None) for a in sorted(analyses, key=lambda a: a.best.score, reverse=True)[:5]],
        "risk": ctx.risk(settings, now).to_dict(),
    }


@router.get("/stocks")
def search(q: str = Query("", max_length=40), ctx: AppContext = Depends(get_ctx)):
    q = q.strip()
    items = [s for s in ctx.catalog().values() if not q or q in s.code or q in s.name]
    return [{"code": s.code, "name": s.name, "market": s.market, "shortable": s.shortable} for s in items[:50]]


@router.get("/stocks/{code}")
def stock(code: str, ctx: AppContext = Depends(get_ctx)):
    info = ctx.provider.stock(code)
    if info is None:
        raise HTTPException(404, "銘柄が見つかりません")
    now = ctx.now()
    try:
        q = ctx.provider.quote(code, now)
    except ProviderError as e:
        raise HTTPException(503, str(e)) from e
    return {"code": info.code, "name": info.name, "market": info.market, "shortable": info.shortable,
            "price": q.price, "prev_close": q.prev_close, "change": round(q.price - q.prev_close, 2),
            "change_pct": round((q.price / q.prev_close - 1) * 100, 2) if q.prev_close else None,
            "bid": q.bid, "ask": q.ask, "as_of": q.as_of.isoformat(), "status": status_dict(ctx, now),
            "data": ctx.quality(code, now).to_dict()}


def _series(t: list[int], x: np.ndarray) -> list[dict]:
    return [{"time": ti, "value": round(float(v), 4)} for ti, v in zip(t, x) if not np.isnan(v)]


def _chart_time(b: Bar) -> int:
    # チャートは UTC で目盛りを描くため、日本時間の見た目になるよう9時間ずらす
    return int((b.t.replace(tzinfo=None) - datetime(1970, 1, 1)).total_seconds())


@router.get("/stocks/{code}/bars")
def bars(code: str, tf: Literal["1m", "3m", "5m", "15m", "30m", "1d"] = "5m", ctx: AppContext = Depends(get_ctx)):
    info = ctx.provider.stock(code)
    if info is None:
        raise HTTPException(404, "銘柄が見つかりません")
    now = ctx.now()
    session = latest_session_date(now)
    q = ctx.quality(code, now)
    try:
        if tf == "1d":
            data = ctx.provider.daily(code, session, 120)
            today = ctx.provider.intraday(code, session, now) if market_phase(now) != "pre" else []
            if data and data[-1].t.date() == session:
                today = []  # 日足提供元に当日の確定日足がある
            if today:
                data.append(Bar(data[-1].t.replace(year=session.year, month=session.month, day=session.day),
                                today[0].o, max(b.h for b in today), min(b.l for b in today), today[-1].c,
                                sum(b.v for b in today)))
            vw = None
        else:
            days = {"1m": 1, "3m": 2, "5m": 2, "15m": 5, "30m": 5}[tf]
            if q.kind == "eod_minute" and q.minute_target_date:
                # 日次更新の分足は「当日」ではなく、取得できた最新の対象日を表示する（現在値ではない）
                session = q.minute_target_date
            ds = [session]
            for _ in range(days - 1):
                ds.insert(0, previous_trading_day(ds[0]))
            raw: list[Bar] = []
            for d in ds:
                raw += ctx.provider.intraday(code, d, now)
            data = resample(raw, TIMEFRAMES[tf])
            today = [b for b in raw if b.t.date() == session]
            a1 = ind.arrays(today) if today else None
            vw = None
            if a1 is not None:
                v = ind.vwap(a1["h"], a1["l"], a1["c"], a1["v"])
                tfb = resample(today, TIMEFRAMES[tf])
                # 各足の終わりの VWAP
                ends, j = [], 0
                for b in tfb:
                    while j < len(today) and (today[j].t - b.t).total_seconds() < TIMEFRAMES[tf] * 60:
                        j += 1
                    ends.append(j - 1)
                vw = _series([_chart_time(b) for b in tfb], np.array([v[e] for e in ends]))
    except ProviderError as e:
        raise HTTPException(503, str(e)) from e
    meta = {"data": q.to_dict(), "target_date": session.isoformat() if tf != "1d" else None}
    if not data:
        return {"code": code, "tf": tf, "bars": [], "overlays": {}, "status": status_dict(ctx, now), **meta}
    t = [_chart_time(b) for b in data]
    a = ind.arrays(data)
    up, mid, lo = ind.bollinger(a["c"])
    line, sig, hist = ind.macd(a["c"])
    return {
        "code": code, "tf": tf, "status": status_dict(ctx, now), **meta,
        "bars": [{"time": ti, "open": b.o, "high": b.h, "low": b.l, "close": b.c, "volume": b.v,
                  "missing": int(getattr(b, "missing", 0)), "confirmed": bool(getattr(b, "confirmed", True))}
                 for ti, b in zip(t, data)],
        "overlays": {"sma5": _series(t, ind.sma(a["c"], 5)), "sma25": _series(t, ind.sma(a["c"], 25)),
                     "sma75": _series(t, ind.sma(a["c"], 75)), "bb_upper": _series(t, up),
                     "bb_lower": _series(t, lo), "vwap": vw or []},
        "oscillators": {"rsi": _series(t, ind.rsi(a["c"])), "macd": _series(t, line),
                        "signal": _series(t, sig), "hist": _series(t, hist)},
    }


FORECAST_DISCLAIMER = ("直近の値動きの大きさから計算した統計的な目安で、将来の株価を保証するものではありません。"
                       "急なニュースや大口の注文などは反映できません。売買はご自身の判断で行ってください。")
FORECAST_STATES = ("realtime", "delayed", "sample")  # 予想を出してよいデータ状態（当日の分足が新しいもの）


@router.get("/stocks/{code}/forecast")
def stock_forecast(code: str, steps: int = Query(6, ge=1, le=12), ctx: AppContext = Depends(get_ctx)):
    """株価の予想レンジ（5分足 steps 本先まで）。データが新しくないとき・取引時間外は出さない。"""
    info = ctx.provider.stock(code)
    if info is None:
        raise HTTPException(404, "銘柄が見つかりません")
    now = ctx.now()
    q = ctx.quality(code, now)
    base = {"code": code, "name": info.name, "tf": "5m", "steps": steps, "data": q.to_dict(),
            "disclaimer": FORECAST_DISCLAIMER, "method": "ボラティリティ（5分足の値動きの標準偏差）による予想レンジ"}
    if q.state not in FORECAST_STATES:
        reason = {
            "eod_minute": "日次更新の分足データ（リアルタイムではない）のため、予想しません",
            "daily": "日足のみのデータのため、当日の予想はしません",
            "stale": "データが古いため予想しません。株価データを更新してください",
        }.get(q.state, f"データの状態（{q.message}）のため予想しません")
        return {**base, "available": False, "reason": reason}
    phase = market_phase(now)
    if phase not in ("open", "lunch"):
        return {**base, "available": False, "reason": "取引時間外のため予想しません（次の取引日の値動きは予想しません）"}
    session = latest_session_date(now)
    ds = [session]
    for _ in range(4):
        ds.insert(0, previous_trading_day(ds[0]))
    try:
        raw: list[Bar] = []
        for d in ds:
            try:
                raw += ctx.provider.intraday(code, d, now)
            except ProviderError:
                if d == session:
                    raise
    except ProviderError as e:
        return {**base, "available": False, "reason": f"分足を取得できません（{e}）"}
    bars = [b for b in resample(raw, 5, drop_incomplete=True, now=now)]
    f = make_forecast(bars, steps)
    today = [b for b in bars if b.t.astimezone(JST).date() == session]
    if f is None or not today:
        return {**base, "available": False, "reason": "予想に必要な5分足が足りません（寄り付き直後・欠けが多いなど）"}
    if not f.points:
        return {**base, "available": False, "reason": "大引けが近いため予想しません"}
    history = [{"time": b.t.isoformat(), "close": b.c, "high": b.h, "low": b.l} for b in today[-36:]]
    return {**base, "available": True, "sample": q.state == "sample", "reference_only": q.state == "delayed",
            "history": history, **f.to_dict()}


@router.get("/screening")
def screening(mode: Mode | None = None, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    settings = get_settings(db)
    now = ctx.now()
    m = mode or settings.mode
    res = ctx.screening(settings, m, now)
    return {**res.to_dict(), "status": status_dict(ctx, now), "risk": ctx.risk(settings, now).to_dict(),
            "thresholds": dict(zip(("strong", "candidate"), settings.thresholds(m)))}


def _analysis(code: str, mode: Mode | None, ctx: AppContext, db: Session) -> dict:
    info = ctx.provider.stock(code)
    if info is None:
        if code in _catalog_safe(ctx):
            raise HTTPException(409, "この銘柄の株価データはまだ取得していません。ウォッチリストに追加して「株価データ更新」を押してください")
        raise HTTPException(404, "銘柄が見つかりません")
    settings = get_settings(db)
    now = ctx.now()
    m = mode or settings.mode
    try:
        f = load_features(ctx.provider, info, latest_session_date(now), now)
    except ProviderError:
        f = None
    q = ctx.quality(code, now)
    base = {"code": code, "name": info.name, "market": info.market, "mode": m, "status": status_dict(ctx, now),
            "data": q.to_dict()}
    if q.state in ("error", "invalid", "insufficient", "none"):
        return {**base, "available": False, "reason": q.message, "daily_summary": None}
    if q.state in ("daily", "eod_minute") or (q.state == "stale" and q.kind in ("daily", "eod_minute")):
        daily = ctx.provider.daily(code, latest_session_date(now), 120)
        if q.kind == "eod_minute":
            target = q.minute_target_date.strftime("%m/%d") if q.minute_target_date else "不明"
            reason = (f"このデータは日次更新の分足（対象日 {target}）で、リアルタイムではありません。"
                      "過去分析・バックテスト用のため、取引中の新規エントリー判定はできません")
        else:
            reason = "このデータ提供元は日足のみのため、当日のデイトレード判定はできません（日足分析のみ）"
        return {**base, "available": False, "daily_summary": daily_summary(daily), "reason": reason}
    if f is None:
        return {**base, "available": False, "daily_summary": None,
                "reason": "判定に必要なデータが足りません（寄り付き直後・データ取得前など）"}
    a = analyze(f, settings, m, ctx.risk(settings, now))
    a.data_state = q.state
    if q.state == "stale":
        a.blocked_by_data = ["データが古いため新規の判定を停止しています（株価データを更新してください）"]
    return {**base, **a.to_dict(), "available": True,
            "thresholds": dict(zip(("strong", "candidate"), settings.thresholds(m))),
            "settings": {"capital": settings.capital, "min_rr": settings.min_rr,
                         "max_loss_per_trade_pct": settings.max_loss_per_trade_pct}}


def _catalog_safe(ctx: AppContext) -> dict:
    try:
        return ctx.catalog()
    except ProviderError:
        return {}


@router.get("/analysis/{code}")
def analysis(code: str, mode: Mode | None = None, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    return _analysis(code, mode, ctx, db)


@router.post("/analysis/{code}/explain", dependencies=[Depends(require_token)])
def explain(code: str, mode: Mode | None = None, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    a = _analysis(code, mode, ctx, db)
    if not a["available"]:
        raise HTTPException(409, a["reason"])
    key_src = f"{code}|{a['mode']}|{a['features']['as_of']}|{a['score']}|{a['label']}|{a['direction']}"
    key = hashlib.sha256(key_src.encode()).hexdigest()[:40]
    row = db.scalar(select(AiExplanation).where(AiExplanation.cache_key == key))
    if row is None:
        r = ctx.explainer.explain(a)
        row = AiExplanation(cache_key=key, source=r.source, content={**r.content, "note": r.note})
        db.add(row)
        db.commit()
    return {"source": row.source, "as_of": a["features"]["as_of"], **row.content}


__all__ = ["router", "status_dict", "JST"]
