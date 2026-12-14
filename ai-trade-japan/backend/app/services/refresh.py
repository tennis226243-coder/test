"""「株価データ更新」の処理。

1. 利用できる提供元（優先順）から、対象銘柄の日足・分足・気配を取得する
2. 銘柄コード・株価・時刻・データの種類を検査する（app.data.quality）
3. 複数の提供元があれば、同じ時刻・同じ時間足の足どうしで照合する
4. 優先順位の高い提供元の正常なデータを採用し、保存する（失敗した銘柄は前回のデータを「取得失敗」として残す）
5. 指標・AI銘柄選定を再計算し、必要な通知を作る

一部の提供元・銘柄が失敗しても、成功したものは反映する。
"""
from __future__ import annotations

import logging
import threading
import time as _time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.features import PRIOR_DAYS
from app.data.market import JST, latest_session_date, previous_trading_day, trading_days_back
from app.data.providers.base import Bar, MarketDataProvider, NotYetUpdated, ProviderError, RateLimitError
from app.data.quality import (
    Issue, check_bars, check_code, cross_check, enough_data, expected_daily_date, has_invalid, kind_of,
)
from app.data.store import IndexData, StockData
from app.data.universe import StockInfo
from app.db.models import DataRefreshRun, JobLock, PriceBar, StockDataStatus, WatchlistItem
from app.db.repo import aware, get_settings

log = logging.getLogger(__name__)

DAILY_DAYS = 120
INTRADAY_DAYS = PRIOR_DAYS + 1
LOCK_NAME = "data_refresh"
MANUAL_MIN_INTERVAL_SAMPLE = 3  # 秒
MANUAL_MIN_INTERVAL_REAL = 60  # 実データは提供元への過剰なアクセスを避ける


class RefreshBusy(Exception):
    def __init__(self, run_id: int | None):
        super().__init__("株価データを更新中です")
        self.run_id = run_id


class RefreshTooSoon(Exception):
    def __init__(self, wait_sec: int):
        super().__init__(f"前回の更新から間もないため、{wait_sec}秒ほど待ってから更新してください")
        self.wait_sec = wait_sec


# ---- ロック（二重実行の防止） ----
def acquire_lock(db: Session, owner: str, ttl_sec: int, now: datetime) -> bool:
    exp = now + timedelta(seconds=ttl_sec)
    db.add(JobLock(name=LOCK_NAME, owner=owner, expires_at=exp))
    try:
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
    row = db.get(JobLock, LOCK_NAME)
    if row is None:
        return acquire_lock(db, owner, ttl_sec, now)
    if aware(row.expires_at) > now:
        return False
    # 期限切れのロックは、条件付き更新で1つの処理だけが引き継ぐ
    r = db.execute(update(JobLock).where(JobLock.name == LOCK_NAME, JobLock.owner == row.owner)
                   .values(owner=owner, expires_at=exp))
    db.commit()
    return r.rowcount == 1


def release_lock(db: Session, owner: str) -> None:
    db.execute(delete(JobLock).where(JobLock.name == LOCK_NAME, JobLock.owner == owner))
    db.commit()


# ---- 取得 ----
@dataclass
class Fetched:
    source: MarketDataProvider
    status: str  # ok / invalid / error / insufficient
    daily: list[Bar] = field(default_factory=list)
    intraday: dict[date, list[Bar]] = field(default_factory=dict)
    bid: float | None = None
    ask: float | None = None
    issues: list[Issue] = field(default_factory=list)
    error: str | None = None


def _intraday_days(src: MarketDataProvider, now: datetime) -> list[date]:
    cap = src.capabilities
    if cap.intraday_today:
        return trading_days_back(latest_session_date(now), INTRADAY_DAYS)
    if cap.history_intraday:  # 前営業日までの分足（当日分は取得できない）
        return trading_days_back(expected_daily_date(now), INTRADAY_DAYS)
    return []


def fetch_stock(src: MarketDataProvider, info: StockInfo, now: datetime) -> Fetched:
    """1つの提供元から1銘柄を取得して検査する。RateLimitError はそのまま投げる。"""
    cap = src.capabilities
    code = info.code
    issues = check_code(code)
    if issues:
        return Fetched(src, "invalid", issues=issues, error=issues[0].message)
    session = latest_session_date(now)
    # 日次更新の提供元は、更新済みのはずの日（16:30 より前なら前営業日）までを求める
    daily_end = expected_daily_date(now) if cap.latency == "eod" else previous_trading_day(session)
    try:
        daily = sorted(src.daily(code, daily_end, DAILY_DAYS), key=lambda b: b.t)
    except RateLimitError:
        raise
    except (ProviderError, KeyError) as e:
        return Fetched(src, "error", error=str(e) or "日足を取得できません")
    issues += check_bars(daily, "1d", now)

    intraday: dict[date, list[Bar]] = {}
    days = _intraday_days(src, now)
    for d in days:
        try:
            bars = sorted(src.intraday(code, d, now), key=lambda b: b.t)
        except RateLimitError:
            raise
        except NotYetUpdated as e:
            # 更新予定時刻を過ぎていても、取得して確認できるまでは「未更新」。空の日は保存しない
            if cap.intraday_today:
                return Fetched(src, "error", daily=daily, error=str(e))
            issues.append(Issue("warning", "minute_not_updated", f"{d:%m/%d} の分足は未更新です（{e}）"))
            continue
        except (ProviderError, KeyError) as e:
            if cap.intraday_today:
                return Fetched(src, "error", daily=daily, error=str(e) or "分足を取得できません")
            issues.append(Issue("warning", "intraday_missing", f"{d:%m/%d} の分足を取得できません（{e}）"))
            continue
        if any(b.t.astimezone(JST).date() != d for b in bars):
            issues.append(Issue("invalid", "wrong_day", f"{d:%m/%d} の分足に別の日の足が含まれています"))
        prev = [b for b in daily if b.t.date() < d]
        issues += check_bars(bars, "1m", now, prev[-1].c if prev else None, f"{d:%m/%d} の1分足")
        intraday[d] = bars

    bid = ask = None
    if cap.quote and cap.intraday_today:
        try:
            q = src.quote(code, now)
            bid, ask = q.bid, q.ask
            if q.code != code:
                issues.append(Issue("invalid", "code_mismatch", "気配の銘柄コードが要求と一致しません"))
            if bid is not None and ask is not None and (bid <= 0 or ask <= 0 or ask < bid):
                issues.append(Issue("invalid", "bad_quote", "気配値（売り・買い）が正しくありません"))
        except RateLimitError:
            raise
        except (ProviderError, KeyError):
            issues.append(Issue("warning", "quote_missing", "気配値を取得できませんでした（スプレッドは判定に使いません）"))

    if has_invalid(issues):
        first = next(i for i in issues if i.level == "invalid")
        return Fetched(src, "invalid", daily, intraday, bid, ask, issues, first.message)
    if not enough_data(daily):
        return Fetched(src, "insufficient", daily, intraday, bid, ask, issues, "日足の本数が足りません")
    return Fetched(src, "ok", daily, intraday, bid, ask, issues)


def fetch_index(src: MarketDataProvider, code: str, now: datetime) -> IndexData:
    cap = src.capabilities
    session = latest_session_date(now)
    kind = kind_of(cap.latency)
    try:
        daily_end = expected_daily_date(now) if cap.latency == "eod" else previous_trading_day(session)
        daily = sorted(src.index_daily(code, daily_end, DAILY_DAYS), key=lambda b: b.t)
        intraday: dict[date, list[Bar]] = {}
        if cap.intraday_today:
            for d in trading_days_back(session, 2):
                intraday[d] = sorted(src.index_intraday(code, d, now), key=lambda b: b.t)
    except RateLimitError:
        raise
    except (ProviderError, KeyError) as e:
        return IndexData(code, src.name, kind, now, error=str(e) or "取得できません")
    issues = check_bars(daily, "1d", now)
    for bars in intraday.values():
        issues += [i for i in check_bars(bars, "1m", now) if i.code != "abnormal_move"]
    if has_invalid(issues):
        return IndexData(code, src.name, kind, now, error="データに不整合があるため使用しません")
    return IndexData(code, src.name, kind, now, daily, intraday)


# ---- 全体 ----
def ordered_sources(sources: list[MarketDataProvider], priority: list[str]) -> list[MarketDataProvider]:
    if not priority:
        return list(sources)
    rank = {n: i for i, n in enumerate(priority)}
    return sorted(sources, key=lambda s: rank.get(s.name, len(rank) + sources.index(s)))


def min_manual_interval(sources: list[MarketDataProvider]) -> int:
    return MANUAL_MIN_INTERVAL_SAMPLE if all(s.is_sample for s in sources) else MANUAL_MIN_INTERVAL_REAL


def run_refresh(ctx, run_id: int, now: datetime, trigger: str) -> dict:
    """更新の本体（ロックは呼び出し側で取得済み）。結果の要約を返し、DB に保存する。"""
    started = _time.monotonic()
    deadline = started + ctx.cfg.refresh_timeout_sec
    with ctx.db.SessionLocal() as db:
        settings = get_settings(db)
        watch_codes = [w.code for w in db.scalars(select(WatchlistItem)).all()]
    sources = ordered_sources(ctx.sources, settings.source_priority)

    src_summary: dict[str, dict] = {
        s.name: {"name": s.name, "label": s.label, "kind": kind_of(s.capabilities.latency), "ok": 0,
                 "failed": 0, "invalid": 0, "errors": Counter(), "aborted": None,
                 "daily_target": None, "minute_target": None, "minute_not_updated": 0}
        for s in sources}

    # 対象銘柄（提供元の銘柄一覧に載っているもの）
    infos: dict[str, StockInfo] = {}
    for s in sources:
        try:
            known = {i.code: i for i in s.universe()}
            # 提供元の対象銘柄・ウォッチリスト・個別に取得した銘柄（手元にある銘柄）を更新する
            for c in list(s.target_codes()) + watch_codes + list(ctx.store.stocks):
                if c in known and c not in infos:
                    infos[c] = known[c]
        except RateLimitError as e:
            src_summary[s.name]["aborted"] = str(e)
        except (ProviderError, KeyError) as e:
            src_summary[s.name]["aborted"] = f"銘柄一覧を取得できません：{e}"

    # 一括取得できる提供元は先に取る
    for s in sources:
        if src_summary[s.name]["aborted"] or not s.capabilities.history_intraday or s.capabilities.intraday_today:
            continue
        days = _intraday_days(s, now)
        if days:
            try:
                s.prefetch(list(infos), days[0], days[-1])
            except RateLimitError as e:
                src_summary[s.name]["aborted"] = str(e)
            except ProviderError as e:
                log.warning("分足の一括取得に失敗: %s", e)

    previous = ctx.store.stocks
    new_stocks: dict[str, StockData] = {}
    adopted_count: Counter[str] = Counter()
    warnings: list[str] = []
    timed_out = False
    for code, info in infos.items():
        results: list[Fetched] = []
        for s in sources:
            sm = src_summary[s.name]
            if sm["aborted"]:
                results.append(Fetched(s, "error", error=sm["aborted"]))
                continue
            if _time.monotonic() > deadline:
                timed_out = True
                results.append(Fetched(s, "error", error="時間内に取得できませんでした（タイムアウト）"))
                continue
            try:
                f = fetch_stock(s, info, now)
            except RateLimitError as e:
                sm["aborted"] = str(e)
                f = Fetched(s, "error", error=str(e))
            results.append(f)
        for f in results:
            sm = src_summary[f.source.name]
            _track_targets(sm, f, now)
            if f.status == "ok":
                sm["ok"] += 1
            elif f.status == "invalid":
                sm["invalid"] += 1
                sm["errors"][f.error or "データ不整合"] += 1
            else:
                sm["failed"] += 1
                sm["errors"][f.error or "取得できません"] += 1
        new_stocks[code] = _merge(code, info, results, previous.get(code), now, settings.crosscheck_tolerance_pct)
        sd = new_stocks[code]
        if not sd.from_previous and sd.status == "ok":
            adopted_count[sd.source] += 1
        warnings += [f"{info.name}（{code}）：{i.message}" for i in sd.issues if i.code == "crosscheck_mismatch"]

    # 指数
    new_indices: dict[str, IndexData] = {}
    for idx in ("N225", "TOPIX"):
        for s in sources:
            if idx in s.capabilities.indices and not src_summary[s.name]["aborted"]:
                try:
                    data = fetch_index(s, idx, now)
                except RateLimitError as e:
                    src_summary[s.name]["aborted"] = str(e)
                    continue
                new_indices[idx] = data
                if not data.error:
                    break
        if idx not in new_indices:
            new_indices[idx] = IndexData(idx, "", "none", now, error="この指数を提供するデータ提供元がありません")

    ctx.store.replace(new_stocks, new_indices, now)
    ctx.invalidate()

    counts = Counter(sd.status for sd in new_stocks.values())
    ok = counts.get("ok", 0)
    failed = len(new_stocks) - ok
    status = "done" if failed == 0 and ok > 0 else ("partial" if ok > 0 else "error")
    message = _message(status, ok, failed, timed_out, src_summary)
    summary = {
        "run_id": run_id, "trigger": trigger, "status": status, "message": message,
        "data_time": now.isoformat(), "duration_ms": int((_time.monotonic() - started) * 1000),
        "stocks": {"total": len(new_stocks), "ok": ok, "failed": counts.get("error", 0),
                   "invalid": counts.get("invalid", 0), "insufficient": counts.get("insufficient", 0)},
        "sources": [{**{k: x for k, x in v.items() if k not in ("daily_target", "minute_target")},
                     "daily_target_date": v["daily_target"].isoformat() if v["daily_target"] else None,
                     "minute_target_date": v["minute_target"].isoformat() if v["minute_target"] else None,
                     "fetched_at": now.isoformat(),
                     "errors": [{"message": m, "count": n} for m, n in v["errors"].most_common(5)]}
                    for v in src_summary.values()],
        "data_kinds": data_kind_results(sources, src_summary, now),
        "adopted": dict(adopted_count), "warnings": warnings[:20],
        "indices": {k: {"source": v.source, "kind": v.kind, "error": v.error} for k, v in new_indices.items()},
    }
    with ctx.db.SessionLocal() as db:
        _persist(db, new_stocks, new_indices, run_id, now)
        db.commit()

    # 再計算と通知（同じデータで AI 銘柄選定をやり直す）。終わってから「完了」にする。
    if ok > 0:
        from app.services.signals import run_scan
        try:
            created = run_scan(ctx, now)
            res = ctx.screening(settings, settings.mode, now)
            summary["screening"] = {"mode": settings.mode, "candidates": len(res.candidates),
                                    "scanned": res.scanned, "excluded": res.excluded}
            summary["notifications"] = len(created)
        except Exception as e:  # noqa: BLE001 - データ更新自体は成功しているので、選定の失敗は別に記録する
            log.exception("更新後の銘柄選定に失敗しました")
            summary["screening_error"] = f"更新後の銘柄選定に失敗しました（{type(e).__name__}）"
    with ctx.db.SessionLocal() as db:
        run = db.get(DataRefreshRun, run_id)
        run.status, run.summary, run.message = status, dict(summary), message
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
    ctx.hub.broadcast_threadsafe({"type": "refresh", "data": {"run_id": run_id, "status": status}})
    return summary


def _track_targets(sm: dict, f: Fetched, now: datetime) -> None:
    """提供元ごとに、実際に取得できたデータの対象日（取得日時とは別）を記録する。"""
    if f.status not in ("ok", "insufficient"):
        return
    if f.daily:
        d = max(b.t.astimezone(JST).date() for b in f.daily)
        sm["daily_target"] = max(sm["daily_target"] or d, d)
    days = [d for d, bars in f.intraday.items() if bars]
    if days:
        sm["minute_target"] = max(sm["minute_target"] or max(days), max(days))
    sm["minute_not_updated"] += sum(1 for i in f.issues if i.code == "minute_not_updated")


def data_kind_results(sources: list[MarketDataProvider], src_summary: dict, now: datetime) -> list[dict]:
    """更新結果を「提供元 × データの種類」ごとにまとめる（更新済み・未更新・失敗をはっきり分ける）。

    更新予定時刻を過ぎていても、取得して対象日を確認できなければ「未更新」とする。
    """
    out = []
    for s in sources:
        sm = src_summary[s.name]
        for role in s.capabilities.roles():
            kind = role["kind"]
            if kind == "daily":
                target, expected = sm["daily_target"], expected_daily_date(now)
            elif kind == "eod_minute":
                target, expected = sm["minute_target"], expected_daily_date(now)
            else:  # realtime / delayed / sample：当日の分足
                target, expected = sm["minute_target"], latest_session_date(now)
            if sm["aborted"] or (sm["ok"] == 0 and (sm["failed"] or sm["invalid"])):
                status = "failed"
                msg = f"取得に失敗しました（{sm['aborted'] or '全銘柄で取得できませんでした'}）"
            elif target is None:
                status, msg = "not_updated", "取得できたデータがありません（未更新）"
            elif target < expected:
                status = "not_updated"
                msg = (f"未更新：最新の対象日は {target:%m/%d}。{expected:%m/%d} 分はまだ取得を確認できていません"
                       + ("（提供元の更新待ち）" if kind in ("daily", "eod_minute") else ""))
            else:
                status, msg = "updated", f"更新しました（対象日 {target:%m/%d}）"
            if kind == "eod_minute" and sm["minute_not_updated"]:
                msg += f"。{sm['minute_not_updated']}銘柄で当日分の分足が未更新です"
            out.append({**role, "source": s.name, "source_label": s.label, "status": status, "message": msg,
                        "target_date": target.isoformat() if target else None,
                        "expected_date": expected.isoformat(), "fetched_at": now.isoformat()})
    return out


def _message(status: str, ok: int, failed: int, timed_out: bool, src_summary: dict) -> str:
    if status == "done":
        return f"{ok}銘柄の株価データを更新しました"
    parts = [f"{ok}銘柄を更新、{failed}銘柄は取得できませんでした"] if ok else ["株価データを取得できませんでした"]
    if timed_out:
        parts.append("時間内に終わらなかった銘柄があります")
    for v in src_summary.values():
        if v["aborted"]:
            parts.append(f"{v['label']}：{v['aborted']}")
    return "。".join(parts)


def _merge(code: str, info: StockInfo, results: list[Fetched], prev: StockData | None, now: datetime,
           tolerance: float) -> StockData:
    tried = [{"source": f.source.name, "label": f.source.label, "status": f.status, "error": f.error,
              "daily_bars": len(f.daily), "intraday_bars": sum(len(v) for v in f.intraday.values())}
             for f in results]
    usable = [f for f in results if f.status == "ok"] or [f for f in results if f.status == "insufficient"]
    if usable:
        main = usable[0]
        issues = list(main.issues)
        session = latest_session_date(now)
        for other in usable[1:]:
            for tf, a, b in (("1d", main.daily, other.daily),
                             ("1m", main.intraday.get(session, []), other.intraday.get(session, []))):
                i = cross_check(code, a, b, tf, tolerance, main.source.label, other.source.label)
                if i:
                    issues.append(i)
        cap = main.source.capabilities
        kind = kind_of(cap.latency)
        if kind == "daily" and any(main.intraday.values()):
            kind = "eod_minute"  # 日次更新の分足（J-Quants 分足アドオンなど）。リアルタイムとは別物
        return StockData(info, main.source.name, main.source.label, kind, cap.delay_sec, now,
                         main.status, main.daily, main.intraday, main.bid, main.ask, issues, main.error,
                         False, tried)
    worst = next((f for f in results if f.status == "invalid"), results[0] if results else None)
    status = "invalid" if worst and worst.status == "invalid" else "error"
    error = worst.error if worst else "データ提供元がありません"
    issues = worst.issues if worst else []
    if prev is not None and (prev.daily or prev.intraday):
        # 前回のデータは残すが「取得失敗」として扱い、現在値・判定には使わない
        return StockData(prev.info, prev.source, prev.source_label, prev.kind, prev.delay_sec, prev.fetched_at,
                         status, prev.daily, prev.intraday, None, None, issues, error, True, tried)
    src = worst.source if worst else None
    return StockData(info, src.name if src else "", src.label if src else "",
                     kind_of(src.capabilities.latency) if src else "none", 0, now, status,
                     issues=issues, error=error, sources_tried=tried)


# ---- 保存・読み込み ----
def _utc(dt: datetime) -> datetime:
    """SQLite はタイムゾーンを保存しないため、保存は UTC にそろえる（読み込み時に aware() で日本時間へ）。"""
    return dt.astimezone(timezone.utc)


def _bar_rows(code: str, tf: str, bars: list[Bar], source: str, at: datetime) -> list[dict]:
    at = _utc(at)
    return [{"code": code, "tf": tf, "t": _utc(b.t), "o": b.o, "h": b.h, "l": b.l, "c": b.c, "v": b.v,
             "va": b.va, "source": source, "fetched_at": at} for b in bars]


def _persist(db: Session, stocks: dict[str, StockData], indices: dict[str, IndexData], run_id: int | None,
             now: datetime) -> None:
    fresh = [sd for sd in stocks.values() if not sd.from_previous and (sd.daily or sd.intraday)]
    codes = [sd.info.code for sd in fresh] + [f"^{k}" for k, v in indices.items() if not v.error]
    if codes:
        db.execute(delete(PriceBar).where(PriceBar.code.in_(codes)))
    rows: list[dict] = []
    for sd in fresh:
        rows += _bar_rows(sd.info.code, "1d", sd.daily, sd.source, sd.fetched_at)
        for bars in sd.intraday.values():
            rows += _bar_rows(sd.info.code, "1m", bars, sd.source, sd.fetched_at)
    for k, v in indices.items():
        if not v.error:
            rows += _bar_rows(f"^{k}", "1d", v.daily, v.source, v.fetched_at)
            for bars in v.intraday.values():
                rows += _bar_rows(f"^{k}", "1m", bars, v.source, v.fetched_at)
    for i in range(0, len(rows), 5000):
        db.execute(insert(PriceBar), rows[i:i + 5000])
    for sd in stocks.values():
        row = db.get(StockDataStatus, sd.info.code) or StockDataStatus(code=sd.info.code)
        row.name, row.market, row.shortable, row.topix100 = sd.info.name, sd.info.market, sd.info.shortable, sd.info.topix100
        row.source, row.source_label, row.kind, row.delay_sec = sd.source, sd.source_label, sd.kind, sd.delay_sec
        row.status, row.fetched_at, row.from_previous, row.error = sd.status, _utc(sd.fetched_at), sd.from_previous, sd.error
        row.issues = [i.to_dict() for i in sd.issues]
        row.sources_tried = sd.sources_tried
        row.run_id = run_id
        row.daily_target_date = sd.daily_target_date(now)
        row.minute_target_date = sd.minute_target_date(now)
        db.add(row)
    db.commit()


def load_store(ctx) -> None:
    """起動時に、前回保存したデータを読み込む（取得時刻はそのまま。古ければ「古い」と表示される）。"""
    with ctx.db.SessionLocal() as db:
        # 途中で止まった更新は失敗として閉じる
        db.execute(update(DataRefreshRun).where(DataRefreshRun.status == "running")
                   .values(status="error", message="更新が途中で中断されました", finished_at=datetime.now(timezone.utc)))
        db.execute(delete(JobLock).where(JobLock.name == LOCK_NAME))
        db.commit()
        statuses = db.scalars(select(StockDataStatus)).all()
        if not statuses:
            return
        bars: dict[tuple[str, str], list[Bar]] = {}
        for code, tf, t, o, h, low, c, v, va in db.execute(
                select(PriceBar.code, PriceBar.tf, PriceBar.t, PriceBar.o, PriceBar.h, PriceBar.l, PriceBar.c,
                       PriceBar.v, PriceBar.va).order_by(PriceBar.code, PriceBar.tf, PriceBar.t)):
            bars.setdefault((code, tf), []).append(Bar(aware(t), o, h, low, c, v, va))
        last = db.scalar(select(DataRefreshRun).where(DataRefreshRun.finished_at.is_not(None))
                         .order_by(DataRefreshRun.id.desc()).limit(1))
    stocks: dict[str, StockData] = {}
    for s in statuses:
        info = StockInfo(s.code, s.name, s.market, s.shortable, s.topix100, 0.0, 0.0, 0.0)
        intraday: dict[date, list[Bar]] = {}
        for b in bars.get((s.code, "1m"), []):
            intraday.setdefault(b.t.date(), []).append(b)
        issues = [Issue(i["level"], i["code"], i["message"], i.get("detail") or {}) for i in (s.issues or [])]
        stocks[s.code] = StockData(info, s.source, s.source_label, s.kind, s.delay_sec, aware(s.fetched_at),
                                   s.status, bars.get((s.code, "1d"), []), intraday, None, None, issues,
                                   s.error, s.from_previous, s.sources_tried or [])
    indices: dict[str, IndexData] = {}
    meta = (last.summary or {}).get("indices", {}) if last else {}
    for k in ("N225", "TOPIX"):
        m = meta.get(k, {})
        daily = bars.get((f"^{k}", "1d"), [])
        intraday: dict[date, list[Bar]] = {}
        for b in bars.get((f"^{k}", "1m"), []):
            intraday.setdefault(b.t.date(), []).append(b)
        err = m.get("error") or (None if daily else "指数のデータは取得していません")
        fetched = aware(last.started_at) if last else datetime.now(JST)
        indices[k] = IndexData(k, m.get("source", ""), m.get("kind", "none"), fetched, daily, intraday, err)
    at = max(sd.fetched_at for sd in stocks.values())
    ctx.store.replace(stocks, indices, at)


def start_refresh(ctx, trigger: str, now: datetime, background: bool = True) -> dict:
    """ロックを取って更新を始める。background=False なら終わるまで待って要約を返す。"""
    with ctx.db.SessionLocal() as db:
        last = db.scalar(select(DataRefreshRun).where(DataRefreshRun.finished_at.is_not(None))
                         .order_by(DataRefreshRun.id.desc()).limit(1))
        if last is not None and trigger == "manual":
            wait = min_manual_interval(ctx.sources) - (datetime.now(timezone.utc) - aware(last.finished_at)).total_seconds()
            if wait > 0:
                raise RefreshTooSoon(int(wait) + 1)
        owner = uuid.uuid4().hex
        if not ctx.refresh_mutex.acquire(blocking=False):
            running = db.scalar(select(DataRefreshRun.id).where(DataRefreshRun.status == "running")
                                .order_by(DataRefreshRun.id.desc()).limit(1))
            raise RefreshBusy(running)
        try:
            if not acquire_lock(db, owner, ctx.cfg.refresh_timeout_sec + 120, datetime.now(timezone.utc)):
                running = db.scalar(select(DataRefreshRun.id).where(DataRefreshRun.status == "running")
                                    .order_by(DataRefreshRun.id.desc()).limit(1))
                raise RefreshBusy(running)
            run = DataRefreshRun(trigger=trigger, status="running")
            db.add(run)
            db.commit()
            run_id = run.id
        except BaseException:
            ctx.refresh_mutex.release()
            raise

    def work() -> dict:
        try:
            return run_refresh(ctx, run_id, now, trigger)
        except Exception as e:  # 失敗を記録して画面に出す（握りつぶさない）
            log.exception("株価データの更新に失敗しました")
            with ctx.db.SessionLocal() as db:
                run = db.get(DataRefreshRun, run_id)
                run.status, run.message = "error", f"株価データの更新に失敗しました：{e}"
                run.finished_at = datetime.now(timezone.utc)
                db.commit()
            return {"run_id": run_id, "status": "error", "message": str(e)}
        finally:
            with ctx.db.SessionLocal() as db:
                release_lock(db, owner)
            ctx.refresh_mutex.release()

    if background:
        threading.Thread(target=work, daemon=True).start()
        return {"run_id": run_id, "status": "running"}
    return work()


class UnknownStock(Exception):
    pass


def fetch_single(ctx, code: str, now: datetime) -> StockData:
    """入力された1銘柄だけを、すべての提供元から取得・検査して保存する（個別銘柄の株価取得）。

    全体の更新と同じロックを使い、同時には動かさない。同じ銘柄の連続取得は提供元への過剰な
    アクセスを避けるため間隔を空ける。
    """
    info = ctx.catalog().get(code)
    if info is None:
        raise UnknownStock(code)
    wait = min_manual_interval(ctx.sources) - (_time.monotonic() - ctx.single_fetch_at.get(code, -1e9))
    if wait > 0:
        raise RefreshTooSoon(int(wait) + 1)
    if not ctx.refresh_mutex.acquire(blocking=False):
        raise RefreshBusy(None)
    owner = uuid.uuid4().hex
    try:
        with ctx.db.SessionLocal() as db:
            if not acquire_lock(db, owner, 120, datetime.now(timezone.utc)):
                raise RefreshBusy(None)
            settings = get_settings(db)
        try:
            ctx.single_fetch_at[code] = _time.monotonic()
            results: list[Fetched] = []
            for s in ordered_sources(ctx.sources, settings.source_priority):
                try:
                    if code not in {i.code for i in s.universe()}:
                        results.append(Fetched(s, "error", error="この提供元の銘柄一覧にありません"))
                        continue
                    results.append(fetch_stock(s, info, now))
                except RateLimitError as e:
                    results.append(Fetched(s, "error", error=str(e)))
                except (ProviderError, KeyError) as e:
                    results.append(Fetched(s, "error", error=str(e) or "取得できません"))
            sd = _merge(code, info, results, ctx.store.get(code), now, settings.crosscheck_tolerance_pct)
            ctx.store.put(sd)
            ctx.invalidate()
            with ctx.db.SessionLocal() as db:
                _persist(db, {code: sd}, {}, None, now)
        finally:
            with ctx.db.SessionLocal() as db:
                release_lock(db, owner)
    finally:
        ctx.refresh_mutex.release()
    return sd


def run_dict(r: DataRefreshRun) -> dict:
    return {"id": r.id, "trigger": r.trigger, "status": r.status, "message": r.message,
            "started_at": aware(r.started_at).isoformat(),
            "finished_at": aware(r.finished_at).isoformat() if r.finished_at else None,
            "summary": r.summary}
