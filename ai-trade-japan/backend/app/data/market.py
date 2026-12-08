"""東証の取引時間・営業日・呼値（ティックサイズ）。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")

# 2024年11月5日以降の取引時間
MORNING = (time(9, 0), time(11, 30))
AFTERNOON = (time(12, 30), time(15, 30))

# 東証の休業日（土日以外）。年末年始 12/31〜1/3 は別途判定。
HOLIDAYS: set[date] = {
    date(2026, 1, 12), date(2026, 2, 11), date(2026, 2, 23), date(2026, 3, 20),
    date(2026, 4, 29), date(2026, 5, 4), date(2026, 5, 5), date(2026, 5, 6),
    date(2026, 7, 20), date(2026, 8, 11), date(2026, 9, 21), date(2026, 9, 22),
    date(2026, 9, 23), date(2026, 10, 12), date(2026, 11, 3), date(2026, 11, 23),
    date(2027, 1, 11), date(2027, 2, 11), date(2027, 2, 23), date(2027, 3, 22),
    date(2027, 4, 29), date(2027, 5, 3), date(2027, 5, 4), date(2027, 5, 5),
    date(2027, 7, 19), date(2027, 8, 11), date(2027, 9, 20), date(2027, 9, 23),
    date(2027, 10, 11), date(2027, 11, 3), date(2027, 11, 23),
}


def now_jst() -> datetime:
    return datetime.now(JST)


def is_trading_day(d: date) -> bool:
    if d.weekday() >= 5 or d in HOLIDAYS:
        return False
    if (d.month == 12 and d.day == 31) or (d.month == 1 and d.day <= 3):
        return False
    return True


def previous_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def trading_days_back(end: date, n: int) -> list[date]:
    """end を含む直近 n 営業日（古い順）。end が休日なら直前の営業日から。"""
    out: list[date] = []
    d = end
    while len(out) < n:
        if is_trading_day(d):
            out.append(d)
        d -= timedelta(days=1)
    return list(reversed(out))


def session_minutes(d: date) -> list[datetime]:
    """その日の1分足の開始時刻（JST）。9:00〜11:29 と 12:30〜15:29。"""
    out: list[datetime] = []
    for start, end in (MORNING, AFTERNOON):
        t = datetime.combine(d, start, JST)
        stop = datetime.combine(d, end, JST)
        while t < stop:
            out.append(t)
            t += timedelta(minutes=1)
    return out


def market_phase(now: datetime) -> str:
    """'pre' 寄り前 / 'open' ザラ場 / 'lunch' 昼休み / 'closed' 大引け後・休日"""
    now = now.astimezone(JST)
    if not is_trading_day(now.date()):
        return "closed"
    t = now.time()
    if t < MORNING[0]:
        return "pre"
    if t < MORNING[1]:
        return "open"
    if t < AFTERNOON[0]:
        return "lunch"
    if t < AFTERNOON[1]:
        return "open"
    return "closed"


def latest_session_date(now: datetime) -> date:
    """表示の対象となる取引日。寄り前・休日は直前の営業日。"""
    now = now.astimezone(JST)
    d = now.date()
    if is_trading_day(d) and now.time() >= MORNING[0]:
        return d
    return previous_trading_day(d)


# 呼値の単位（2023年以降）
_STANDARD = [
    (3000, "1"), (5000, "5"), (30000, "10"), (50000, "50"), (300000, "100"),
    (500000, "500"), (3000000, "1000"), (5000000, "5000"), (30000000, "10000"),
    (50000000, "50000"),
]
_TOPIX100 = [
    (1000, "0.1"), (3000, "0.5"), (10000, "1"), (30000, "5"), (100000, "10"),
    (300000, "50"), (1000000, "100"), (3000000, "500"), (10000000, "1000"),
    (30000000, "5000"),
]


def tick_size(price: float, topix100: bool = False) -> float:
    table = _TOPIX100 if topix100 else _STANDARD
    for limit, tick in table:
        if price <= limit:
            return float(tick)
    return float(table[-1][1]) * 10


def ticks_array(prices, topix100: bool = False):
    """numpy 配列版の呼値。"""
    import numpy as np
    table = _TOPIX100 if topix100 else _STANDARD
    conds = [prices <= limit for limit, _ in table]
    vals = [float(t) for _, t in table]
    return np.select(conds, vals, default=float(table[-1][1]) * 10)


def round_array_to_tick(prices, topix100: bool = False, mode: str = "nearest"):
    import numpy as np
    tick = ticks_array(prices, topix100)
    q = prices / tick
    q = {"nearest": np.floor(q + 0.5 + 1e-9), "down": np.floor(q + 1e-9), "up": np.ceil(q - 1e-9)}[mode]
    return np.round(q * tick, 1)


def round_to_tick(price: float, topix100: bool = False, mode: str = "nearest") -> float:
    """呼値に丸める。mode: nearest / down / up"""
    tick = Decimal(str(tick_size(price, topix100)))
    p = Decimal(str(price))
    rounding = {"nearest": ROUND_HALF_UP, "down": ROUND_FLOOR, "up": ROUND_CEILING}[mode]
    q = (p / tick).to_integral_value(rounding=rounding) * tick
    return float(q)


# 制限値幅（基準値段＝通常は前日終値）。基準値段「未満」の上限と値幅。
# 値幅の拡大・縮小などの特例は考慮していない（データ検査では余裕を持たせて使う）。
_LIMIT_WIDTH = [
    (100, 30), (200, 50), (500, 80), (700, 100), (1000, 150), (1500, 300), (2000, 400),
    (3000, 500), (5000, 700), (7000, 1000), (10000, 1500), (15000, 3000), (20000, 4000),
    (30000, 5000), (50000, 7000), (70000, 10000), (100000, 15000), (150000, 30000),
    (200000, 40000), (300000, 50000), (500000, 70000), (700000, 100000), (1000000, 150000),
    (1500000, 300000),
]


def price_limit_width(base_price: float) -> float:
    for upper, width in _LIMIT_WIDTH:
        if base_price < upper:
            return float(width)
    return float(_LIMIT_WIDTH[-1][1])


def limit_prices(base_price: float) -> tuple[float, float]:
    """(ストップ安, ストップ高) の価格。"""
    w = price_limit_width(base_price)
    return max(base_price - w, 1.0), base_price + w


def in_session_bar(t: datetime) -> bool:
    """1分足の開始時刻が取引時間内か。前引け（11:30）・大引け（15:30）の板寄せの足も含める。"""
    t = t.astimezone(JST)
    if not is_trading_day(t.date()):
        return False
    x = t.time()
    return MORNING[0] <= x <= MORNING[1] or AFTERNOON[0] <= x <= AFTERNOON[1]


def expected_data_end(now: datetime) -> datetime:
    """now の時点で、最新のデータが少なくとも届いているはずの時刻（足の終わり）。"""
    now = now.astimezone(JST)
    d = latest_session_date(now)
    if d != now.date():  # 寄り前・休日は直前の営業日の大引け
        return datetime.combine(d, AFTERNOON[1], JST)
    phase = market_phase(now)
    if phase == "lunch":
        return datetime.combine(d, MORNING[1], JST)
    if phase == "closed":
        return datetime.combine(d, AFTERNOON[1], JST)
    return now
