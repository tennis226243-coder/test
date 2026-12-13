"""API を使わずに得た株価（CSV の手動取り込み・利用者の PC からの中継）の読み取り・検査・保存。

- 時刻はすべて日本時間。1分足の時刻は「足の開始時刻」で保存する（ファイルが終了時刻なら1分戻す。どちらかは利用者が指定）。
- 取引時間外・未来の時刻・始値/高値/安値/終値の矛盾・数値でない値は、その行を保存せず理由を返す。
- 取り込んだデータは「手動取り込み」として扱い、リアルタイムとは表示しない（提供元 csv の性質は eod）。
"""
from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.data.market import AFTERNOON, JST, in_session_bar, is_trading_day
from app.data.providers.base import Bar
from app.db.models import ExternalBar, ExternalQuote, ExternalStock

TF = Literal["1m", "1d"]
INDEX_CODES = ("N225", "TOPIX")
STOCK_CODE_RE = re.compile(r"^[0-9][0-9A-Z]{3}$")
MAX_ROWS = 300_000

ALIASES: dict[str, tuple[str, ...]] = {
    "code": ("銘柄コード", "コード", "code", "symbol", "ticker"),
    "name": ("銘柄名称", "銘柄名", "name"),
    "datetime": ("日時", "datetime", "timestamp"),
    "date": ("日付", "年月日", "date"),
    "time": ("時刻", "時間", "time"),
    "o": ("始値", "open", "o"),
    "h": ("高値", "high", "h"),
    "l": ("安値", "low", "l"),
    "c": ("終値", "close", "c"),
    "v": ("出来高", "volume", "vol", "v"),
    "va": ("売買代金", "turnover", "value"),
}


def _norm(s: object) -> str:
    return re.sub(r"[\s　()（）]", "", str(s or "")).lower()


_LOOKUP = {_norm(a): k for k, al in ALIASES.items() for a in al}


def header_map(cells: list[object]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i, c in enumerate(cells):
        k = _LOOKUP.get(_norm(c))
        if k and k not in out:
            out[k] = i
    return out


def normalize_code(raw: object) -> str | None:
    """"7203" / "7203.T" / 7203.0 / "N225" を銘柄コード（または指数コード）にする。"""
    if raw is None:
        return None
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    s = str(raw).strip().upper()
    s = re.sub(r"\.(T|JP|TSE)$", "", s)
    if s in INDEX_CODES or STOCK_CODE_RE.match(s):
        return s
    return None


def parse_number(raw: object) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        x = float(raw)
    else:
        s = str(raw).strip().replace(",", "").replace("，", "")
        if s in ("", "-", "--", "—", "N/A", "null"):
            return None
        try:
            x = float(s)
        except ValueError:
            return None
    return x if math.isfinite(x) else None


def parse_date(raw: object) -> date | None:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    s = str(raw or "").strip()
    m = re.match(r"^(\d{4})[/\-.年]?(\d{1,2})[/\-.月]?(\d{1,2})日?", s)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def parse_time(raw: object) -> time | None:
    if isinstance(raw, datetime):
        return raw.time().replace(microsecond=0)
    if isinstance(raw, time):
        return raw.replace(microsecond=0)
    if isinstance(raw, (int, float)) and 0 <= raw < 1:  # Excel の時刻（1日に対する割合）
        sec = round(raw * 86400)
        return time(sec // 3600, sec // 60 % 60, sec % 60)
    m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", str(raw or "").strip())
    if not m:
        return None
    h, mi, se = int(m[1]), int(m[2]), int(m[3] or 0)
    return time(h, mi, se) if h < 24 and mi < 60 and se < 60 else None


def parse_datetime(raw: object) -> tuple[date | None, time | None]:
    if isinstance(raw, datetime):
        return raw.date(), raw.time().replace(microsecond=0)
    s = str(raw or "").strip()
    parts = re.split(r"[ T]", s, maxsplit=1)
    d = parse_date(parts[0])
    t = parse_time(parts[1][:8]) if len(parts) > 1 else None
    return d, t


@dataclass
class Parsed:
    bars: dict[str, list[Bar]] = field(default_factory=dict)  # code -> bars
    names: dict[str, str] = field(default_factory=dict)
    rejected: Counter = field(default_factory=Counter)  # 理由 -> 件数
    examples: dict[str, int] = field(default_factory=dict)  # 理由 -> 最初の行番号

    def reject(self, reason: str, row: int) -> None:
        self.rejected[reason] += 1
        self.examples.setdefault(reason, row)

    @property
    def total(self) -> int:
        return sum(len(v) for v in self.bars.values())


def rows_to_bars(rows: list[list[object]], tf: TF, now: datetime, default_code: str | None = None,
                 time_basis: Literal["start", "end"] = "start", first_row: int = 1) -> Parsed:
    """表（1行目が見出し）を足にする。見出しの行が途中にあっても、そこから読み直す（RSS の複数ブロック）。"""
    out = Parsed()
    hm: dict[str, int] = {}
    seen: set[tuple[str, datetime]] = set()
    block_code = default_code
    now = now.astimezone(JST)
    for i, row in enumerate(rows):
        n = first_row + i
        cells = list(row)
        cand = header_map(cells)
        if {"o", "h", "l", "c"} <= cand.keys() and ("date" in cand or "datetime" in cand):
            hm = cand
            continue
        if "code" in cand and len(cand) == 1:
            # 「銘柄コード | 7203」の行：その後のブロックの銘柄にする（RSS で銘柄ごとに表を並べた場合）
            j = cand["code"]
            rest = [c for c in cells[j + 1:] if c is not None and str(c).strip() != ""]
            if rest and normalize_code(rest[0]):
                block_code = normalize_code(rest[0])
            continue
        if not hm or all(c is None or str(c).strip() == "" for c in cells):
            continue

        def cell(k: str) -> object:
            j = hm.get(k)
            return cells[j] if j is not None and j < len(cells) else None

        code = normalize_code(cell("code")) if "code" in hm else block_code
        if code is None:
            out.reject("銘柄コードがない、または形式が正しくない", n)
            continue
        if "datetime" in hm:
            d, t = parse_datetime(cell("datetime"))
        else:
            d, t = parse_date(cell("date")), parse_time(cell("time")) if "time" in hm else None
        if d is None:
            out.reject("日付を読み取れない", n)
            continue
        vals = [parse_number(cell(k)) for k in ("o", "h", "l", "c")]
        vol = parse_number(cell("v")) if "v" in hm else None
        if any(x is None for x in vals) or vol is None:
            out.reject("株価・出来高が空欄または数値でない（約定がない足など）", n)
            continue
        o, h, lo, c = vals  # type: ignore[misc]
        if min(o, h, lo, c) <= 0 or vol < 0:
            out.reject("0以下の株価、または負の出来高", n)
            continue
        if h < lo or not (lo <= o <= h and lo <= c <= h):
            out.reject("始値・終値が高値と安値の範囲外", n)
            continue
        if tf == "1m":
            if t is None:
                out.reject("1分足なのに時刻がない", n)
                continue
            if t.second:
                out.reject("時刻が分の区切りではない", n)
                continue
            ts = datetime.combine(d, t, JST) - (timedelta(minutes=1) if time_basis == "end" else timedelta())
            if not in_session_bar(ts):
                out.reject("取引時間外の時刻（時刻の意味「開始・終了」の指定も確認）", n)
                continue
            if ts + timedelta(minutes=1) > now:
                out.reject("まだ終わっていない、または未来の足", n)
                continue
        else:
            if not is_trading_day(d):
                out.reject("取引日ではない日付", n)
                continue
            if d > now.date() or (d == now.date() and now.time() < AFTERNOON[1]):
                out.reject("まだ確定していない、または未来の日足", n)
                continue
            ts = datetime.combine(d, time(0), JST)
        if (code, ts) in seen:
            out.reject("同じ銘柄・時刻の行が重複", n)
            continue
        seen.add((code, ts))
        if "name" in hm and cell("name"):
            out.names.setdefault(code, str(cell("name")).strip()[:100])
        out.bars.setdefault(code, []).append(Bar(ts, o, h, lo, c, vol, parse_number(cell("va"))))
    for v in out.bars.values():
        v.sort(key=lambda b: b.t)
    return out


def decode_csv(content: bytes) -> str:
    for enc in ("utf-8-sig", "cp932"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("文字コードを判別できません（UTF-8 または Shift_JIS の CSV にしてください）")


def parse_csv(content: bytes, tf: TF, now: datetime, default_code: str | None,
              time_basis: Literal["start", "end"] = "start") -> Parsed:
    text = decode_csv(content)
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if len(rows) > MAX_ROWS:
        raise ValueError(f"行数が多すぎます（{MAX_ROWS:,}行まで）。ファイルを分けてください")
    rows = [[c if c != "" else None for c in r] for r in rows]
    parsed = rows_to_bars(rows, tf, now, default_code, time_basis)
    if not parsed.bars and not parsed.rejected:
        raise ValueError("見出し（日付・始値・高値・安値・終値・出来高）が見つかりません")
    return parsed


# ---- 保存 ----
def _utc(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc)


def save_bars(db: Session, source: str, code: str, tf: TF, bars: list[Bar], received_at: datetime) -> tuple[int, int]:
    """同じ時刻の足は置き換える（中継中の足は値が変わるため）。(新規, 更新) を返す。"""
    if not bars:
        return 0, 0
    lo, hi = _utc(bars[0].t), _utc(bars[-1].t)
    existing = {(_as_utc(r.t)): r for r in db.scalars(
        select(ExternalBar).where(ExternalBar.source == source, ExternalBar.code == code, ExternalBar.tf == tf,
                                  ExternalBar.t >= lo, ExternalBar.t <= hi))}
    new = upd = 0
    at = _utc(received_at)
    for b in bars:
        t = _utc(b.t)
        r = existing.get(t)
        if r is None:
            db.add(ExternalBar(source=source, code=code, tf=tf, t=t, o=b.o, h=b.h, l=b.l, c=b.c, v=b.v, va=b.va,
                               received_at=at))
            new += 1
        elif (r.o, r.h, r.l, r.c, r.v, r.va) != (b.o, b.h, b.l, b.c, b.v, b.va):
            r.o, r.h, r.l, r.c, r.v, r.va, r.received_at = b.o, b.h, b.l, b.c, b.v, b.va, at
            upd += 1
    return new, upd


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def load_bars(db: Session, source: str, code: str, tf: TF, start: datetime | None = None,
              end: datetime | None = None) -> list[Bar]:
    q = select(ExternalBar).where(ExternalBar.source == source, ExternalBar.code == code, ExternalBar.tf == tf)
    if start is not None:
        q = q.where(ExternalBar.t >= _utc(start))
    if end is not None:
        q = q.where(ExternalBar.t <= _utc(end))
    return [Bar(_as_utc(r.t).astimezone(JST), r.o, r.h, r.l, r.c, r.v, r.va)
            for r in db.scalars(q.order_by(ExternalBar.t))]


def upsert_stock(db: Session, source: str, code: str, now: datetime, name: str | None = None,
                 market: str | None = None, topix100: bool | None = None, shortable: bool | None = None,
                 filename: str | None = None) -> None:
    row = db.scalar(select(ExternalStock).where(ExternalStock.source == source, ExternalStock.code == code))
    if row is None:
        row = ExternalStock(source=source, code=code, name="", market="不明", topix100=False, shortable=False)
        db.add(row)
    if name:
        row.name = name[:100]
    if market:
        row.market = market
    if topix100 is not None:
        row.topix100 = topix100
    if shortable is not None:
        row.shortable = shortable
    if filename is not None:
        row.filename = filename[:200]
    row.updated_at = _utc(now)


def delete_code(db: Session, source: str, code: str) -> int:
    n = db.execute(delete(ExternalBar).where(ExternalBar.source == source, ExternalBar.code == code)).rowcount
    db.execute(delete(ExternalQuote).where(ExternalQuote.source == source, ExternalQuote.code == code))
    db.execute(delete(ExternalStock).where(ExternalStock.source == source, ExternalStock.code == code))
    return n or 0
