"""取得したデータの検査と、複数の提供元の照合。

方針：
- 異常値は勝手に直さない。1つでも「invalid」があれば、その銘柄の今回のデータは使わない（判定から除外）。
- 「warning」は表示するが、データは使う（例：提供元の間で終値がずれている）。
- 遅延・古さは state として別に判定する（freshness）。
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from app.data.market import (
    JST, expected_data_end, in_session_bar, is_trading_day, previous_trading_day, price_limit_width,
)
from app.data.providers.base import Bar, Latency

CODE_RE = re.compile(r"^[0-9][0-9A-Z]{3}$")
Level = Literal["invalid", "warning", "info"]
# 異常な価格変動とみなす幅：制限値幅のこの倍数を超えたら無効（値幅の拡大などの特例に余裕を持たせる）
LIMIT_MULTIPLIER = 4.0
MIN_DAILY_BARS = 20  # 判定に必要な日足の本数


@dataclass
class Issue:
    level: Level
    code: str
    message: str
    detail: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _finite(x: float) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)


def check_code(code: str) -> list[Issue]:
    if not CODE_RE.match(code or ""):
        return [Issue("invalid", "bad_code", f"銘柄コードの形式が正しくありません（{code!r}）")]
    return []


def check_bars(bars: list[Bar], tf: Literal["1m", "1d"], now: datetime,
               prev_close: float | None = None, label: str = "") -> list[Issue]:
    """足の並び・値・時刻を検査する。bars は古い順を想定。"""
    issues: list[Issue] = []
    name = label or ("1分足" if tf == "1m" else "日足")
    seen: set[datetime] = set()
    prev_t: datetime | None = None
    prev_c: float | None = None
    for b in bars:
        where = b.t.isoformat() if isinstance(b.t, datetime) else str(b.t)
        if not isinstance(b.t, datetime) or b.t.tzinfo is None:
            issues.append(Issue("invalid", "bad_time", f"{name}の時刻にタイムゾーンがありません", {"t": where}))
            continue
        if not all(_finite(x) for x in (b.o, b.h, b.l, b.c, b.v)):
            issues.append(Issue("invalid", "not_number", f"{name}に数値でない値があります", {"t": where}))
            continue
        if min(b.o, b.h, b.l, b.c) <= 0:
            issues.append(Issue("invalid", "nonpositive_price", f"{name}に0以下の株価があります", {"t": where}))
        if b.v < 0:
            issues.append(Issue("invalid", "negative_volume", f"{name}の出来高が負の数です", {"t": where}))
        if b.h < b.l:
            issues.append(Issue("invalid", "high_below_low", f"{name}の高値が安値を下回っています", {"t": where}))
        elif not (b.l <= b.o <= b.h and b.l <= b.c <= b.h):
            issues.append(Issue("invalid", "ohlc_out_of_range", f"{name}の始値・終値が高値と安値の範囲外です",
                                {"t": where}))
        if b.t in seen:
            issues.append(Issue("invalid", "duplicate_bar", f"{name}に同じ時刻の足が重複しています", {"t": where}))
        seen.add(b.t)
        if prev_t is not None and b.t < prev_t:
            issues.append(Issue("invalid", "unordered", f"{name}の時刻の順序が正しくありません", {"t": where}))
        t = b.t.astimezone(JST)
        if tf == "1m":
            if t.second or t.microsecond:
                issues.append(Issue("invalid", "bad_time", f"{name}の時刻が分の区切りではありません", {"t": where}))
            if t + timedelta(minutes=1) > now + timedelta(seconds=5):
                issues.append(Issue("invalid", "future_bar", f"{name}に現在より後の時刻の足があります", {"t": where}))
            if not in_session_bar(t):
                issues.append(Issue("invalid", "out_of_session", f"{name}に取引時間外の足があります", {"t": where}))
            if prev_close and _finite(b.c):
                w = price_limit_width(prev_close) * LIMIT_MULTIPLIER
                if abs(b.c - prev_close) > w or abs(b.h - prev_close) > w or abs(b.l - prev_close) > w:
                    issues.append(Issue("invalid", "abnormal_move",
                                        f"{name}に前日終値から異常に離れた価格があります", {"t": where}))
        else:
            if t.date() > now.astimezone(JST).date():
                issues.append(Issue("invalid", "future_bar", f"{name}に未来の日付があります", {"t": where}))
            if not is_trading_day(t.date()):
                issues.append(Issue("invalid", "non_trading_day", f"{name}に休業日の足があります", {"t": where}))
            if prev_c and _finite(b.c) and abs(b.c - prev_c) > price_limit_width(prev_c) * LIMIT_MULTIPLIER:
                issues.append(Issue("invalid", "abnormal_move", f"{name}に異常な値動きがあります", {"t": where}))
        prev_t, prev_c = b.t, b.c
    return _dedupe(issues)


def _dedupe(issues: list[Issue], keep: int = 3) -> list[Issue]:
    """同じ種類の指摘は最初の数件だけ残し、件数を添える。"""
    out: list[Issue] = []
    counts: dict[str, int] = {}
    for i in issues:
        counts[i.code] = counts.get(i.code, 0) + 1
        if counts[i.code] <= keep:
            out.append(i)
    for i in out:
        if counts[i.code] > keep:
            i.detail["count"] = counts[i.code]
    return out


def has_invalid(issues: list[Issue]) -> bool:
    return any(i.level == "invalid" for i in issues)


def kind_of(latency: Latency) -> str:
    return {"realtime": "realtime", "delayed": "delayed", "eod": "daily", "sample": "sample"}[latency]


def data_end(daily: list[Bar], today_1m: list[Bar]) -> datetime | None:
    """手元のデータがどの時刻までのものか（足の終わり）。"""
    if today_1m:
        return today_1m[-1].t + timedelta(minutes=1)
    if daily:
        return datetime.combine(daily[-1].t.astimezone(JST).date(), datetime.min.time(), JST) + timedelta(hours=15, minutes=30)
    return None


def expected_daily_date(now: datetime, update_hour: tuple[int, int] = (16, 30)) -> date:
    """日足が出そろっているはずの最新の営業日（日足提供元の更新時刻を目安にする）。"""
    now = now.astimezone(JST)
    d = now.date()
    if is_trading_day(d) and (now.hour, now.minute) >= update_hour:
        return d
    return previous_trading_day(d)


def freshness(kind: str, as_of: datetime | None, now: datetime, stale_after_sec: int, delay_sec: int = 0) -> bool:
    """データが十分新しいか。kind は realtime / delayed / daily / eod_minute / sample。

    daily と eod_minute（日次更新の分足）は「提供元が更新したはずの日付」までそろっているかで見る。
    更新予定時刻を過ぎても、実際に取得して対象日を確認できるまでは新しいとはみなさない。
    """
    if as_of is None:
        return False
    if kind in ("daily", "eod_minute"):
        return as_of.astimezone(JST).date() >= expected_daily_date(now)
    allowed = stale_after_sec + (delay_sec if kind == "delayed" else 0)
    return (expected_data_end(now) - as_of).total_seconds() <= allowed


def cross_check(code: str, primary: list[Bar], other: list[Bar], tf: str, tolerance_pct: float,
                primary_name: str, other_name: str) -> Issue | None:
    """同じ時間足・同じ時刻の足だけを比べる。時刻がそろわない場合は比べない（単純比較しない）。"""
    if not primary or not other:
        return None
    om = {b.t: b for b in other}
    diffs = []
    for b in primary:
        o = om.get(b.t)
        if o is None or b.c <= 0:
            continue
        diffs.append((abs(o.c - b.c) / b.c * 100, b, o))
    if not diffs:
        return Issue("info", "crosscheck_skipped",
                     f"{other_name} とは同じ時刻の{('1分足' if tf == '1m' else '日足')}がないため照合していません")
    worst = max(diffs, key=lambda x: x[0])
    if worst[0] > tolerance_pct:
        pct, b, o = worst
        return Issue("warning", "crosscheck_mismatch",
                     f"{primary_name} と {other_name} で終値が {pct:.2f}% 異なります"
                     f"（{b.t.astimezone(JST):%m/%d %H:%M} {b.c:g} と {o.c:g}）。{primary_name} を採用しました",
                     {"tf": tf, "compared": len(diffs), "max_diff_pct": round(pct, 3)})
    return Issue("info", "crosscheck_ok", f"{other_name} と {len(diffs)} 本を照合し、差は許容範囲内でした",
                 {"tf": tf, "compared": len(diffs), "max_diff_pct": round(worst[0], 3)})


def enough_data(daily: list[Bar]) -> bool:
    return len(daily) >= MIN_DAILY_BARS
