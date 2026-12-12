"""1分足から3/5/15/30分足を作る。

集計のきまり：
- 始値＝最初の1分足の始値、高値＝最大、安値＝最小、終値＝最後の1分足の終値、出来高・売買代金＝合計。
- 前場（9:00〜11:30）と後場（12:30〜15:30）ごとに区切り、昼休み・取引時間外をまたぐ足は作らない。
- 前引け（11:30）・大引け（15:30）の板寄せの足は、それぞれ前場・後場の最後の足に含める。
- 欠けている1分足を補わない。欠けがある足には missing（欠けた分の数）を付ける。
  ただし 15:25〜15:29（大引け前の板寄せ受付の時間帯。J-Quants の仕様でも通常は足がない）と、
  板寄せの足（11:30・15:30、約定がなければ足がない）は欠けとして数えない。
- 足の終わりの時刻を過ぎていない足は未確定（confirmed=False）とする。
  ※ 約定がなかった分と、データの欠けは、1分足だけからは区別できない。どちらも欠けとして扱う（安全側）。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.data.market import JST
from app.data.providers.base import Bar

TIMEFRAMES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30}

MORNING = (time(9, 0), time(11, 30))  # 11:30 は前引けの板寄せ
AFTERNOON = (time(12, 30), time(15, 30))  # 15:30 は大引けの板寄せ
CLOSING_GAP = (time(15, 25), time(15, 30))  # この間は通常約定がない（欠けとして数えない）
AUCTION_MINUTES = (time(11, 30), time(15, 30))


@dataclass(frozen=True)
class AggBar(Bar):
    """集計した足。missing は欠けている1分足の数、confirmed は足が確定しているか。"""
    missing: int = 0
    confirmed: bool = True

    @property
    def complete(self) -> bool:
        return self.confirmed and self.missing == 0


def _session(t: time) -> tuple[time, time] | None:
    if MORNING[0] <= t <= MORNING[1]:
        return MORNING
    if AFTERNOON[0] <= t <= AFTERNOON[1]:
        return AFTERNOON
    return None


def _at(d: date, t: time, tz) -> datetime:
    return datetime.combine(d, t, tz)


def _bucket(b: Bar, minutes: int) -> tuple[datetime, datetime, tuple[time, time]] | None:
    """1分足が入る足の（開始, 終了, 場）。取引時間外なら None。"""
    lt = b.t.astimezone(JST)
    sess = _session(lt.time())
    if sess is None:
        return None
    d, tz = lt.date(), b.t.tzinfo or JST
    start = _at(d, sess[0], tz)
    end_of_session = _at(d, sess[1], tz)
    t = b.t if b.t < end_of_session else end_of_session - timedelta(minutes=1)  # 板寄せの足は最後の足へ
    k = int((t - start).total_seconds() // 60) // minutes
    s = start + timedelta(minutes=k * minutes)
    e = min(s + timedelta(minutes=minutes), end_of_session)
    return s, e, sess


def _expected(s: datetime, e: datetime, until: datetime | None) -> list[datetime]:
    """足の中で約定があるはずの分（板寄せの分・15:25〜15:29 は除く）。until より後は数えない。"""
    out = []
    t = s
    while t < e:
        lt = t.astimezone(JST).time()
        if not (CLOSING_GAP[0] <= lt < CLOSING_GAP[1]) and (until is None or t + timedelta(minutes=1) <= until):
            out.append(t)
        t += timedelta(minutes=1)
    return out


def _bar_end(e: datetime, sess: tuple[time, time]) -> datetime:
    """足が確定する時刻（場の最後の足は板寄せの分の終わり）。"""
    if e.astimezone(JST).time() == sess[1]:
        return e + timedelta(minutes=1)
    return e


def resample(bars: list[Bar], minutes: int, drop_incomplete: bool = False,
             now: datetime | None = None) -> list[Bar]:
    """1分足を minutes 分足にまとめる。

    now：データの時点。これより後に終わる足は未確定とする。None のときは、最後の足だけを
    「その足の最後の分の1分足があるか」で判定する（それより前の足は確定済み）。
    drop_incomplete=True なら未確定の足を除く（欠けのある確定足は除かず、missing で示す）。
    """
    if minutes == 1:
        return list(bars)
    groups: dict[datetime, tuple[datetime, tuple[time, time], list[Bar]]] = {}
    order: list[datetime] = []
    for b in bars:
        k = _bucket(b, minutes)
        if k is None:
            continue  # 取引時間外の足は集計しない（品質検査で不正として扱う）
        s, e, sess = k
        if s not in groups:
            groups[s] = (e, sess, [])
            order.append(s)
        groups[s][2].append(b)
    out: list[Bar] = []
    for i, s in enumerate(order):
        e, sess, grp = groups[s]
        grp.sort(key=lambda x: x.t)
        end = _bar_end(e, sess)
        if now is not None:
            confirmed = end <= now
        elif i == len(order) - 1:
            regular = _expected(s, e, None)
            last_t = grp[-1].t
            confirmed = last_t >= e - timedelta(minutes=1) or (bool(regular) and last_t >= regular[-1]) or \
                last_t.astimezone(JST).time() in AUCTION_MINUTES
        else:
            confirmed = True
        until = None if confirmed else (now if now is not None else grp[-1].t + timedelta(minutes=1))
        have = {b.t for b in grp}
        missing = sum(1 for t in _expected(s, e, until) if t not in have)
        if not confirmed and drop_incomplete:
            continue
        va = None if any(b.va is None for b in grp) else sum(b.va for b in grp)  # type: ignore[misc]
        out.append(AggBar(s, grp[0].o, max(b.h for b in grp), min(b.l for b in grp), grp[-1].c,
                          sum(b.v for b in grp), va, missing, confirmed))
    return out
