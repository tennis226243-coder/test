"""バックテスト。

- 各5分足が確定した時点までのデータだけで判定する（先読みしない）。
- 約定は「直後の1分足」の始値 ± スリッページ。直後の1分に約定がない（昼休み・売買停止・閑散）場合は見送る。
- 以降の1分足で利確・損切を判定。同じ足で両方に触れたら損切を優先（保守的）。
- 15:00 より後は新規なし。15:29 以降の足（実データでは大引けの板寄せ 15:30）の終値で強制決済。
- ストップ高・ストップ安（前日終値からの制限値幅）の価格での新規約定は見送る（約定できるか分からないため）。
- 当日の分足がない・検査で不整合が見つかった銘柄は、その日は対象外（理由ごとに件数を記録）。
- 直近5分以上約定がない銘柄（売買停止・閑散の可能性）は新規の対象にしない。
- 保有中の銘柄の約定が途絶えたまま大引けを迎えた場合は、最後の約定値で決済したものとして扱う
  （実際には決済できない可能性がある。結果の注意書きに残す）。
- 手数料・スリッページを差し引く。資金管理（1日の損失上限・同時保有・連敗停止）も適用。
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta

from app.core.features import PRIOR_DAYS, compute_features, make_prior_cache
from app.core.risk import TradeLite, risk_status
from app.core.screening import analyze
from app.core.settings_model import Mode, Settings
from app.data.market import (
    AFTERNOON, JST, MORNING, limit_prices, previous_trading_day, session_minutes, tick_size, trading_days_back,
)
from app.data.providers.base import Bar, MarketDataProvider, ProviderError
from app.data.quality import check_bars, has_invalid

LAST_ENTRY = time(15, 0)
FORCE_EXIT = time(15, 29)
STALE_MINUTES = 5


@dataclass
class BtTrade:
    day: str
    code: str
    name: str
    direction: str
    score: int
    triggers: list[str]
    entry_time: str
    entry: float
    exit_time: str
    exit: float
    shares: int
    reason: str  # take_profit / stop_loss / close
    pnl: float
    hold_minutes: int


@dataclass
class BtMetrics:
    trades: int
    wins: int
    losses: int
    win_rate: float
    total_pnl: float
    gross_profit: float  # 総利益（勝ちトレードの合計）
    gross_loss: float  # 総損失（負けトレードの合計、負の数）
    avg_win: float
    avg_loss: float
    profit_factor: float | None
    max_drawdown: float
    expectancy: float
    max_win_streak: int
    max_loss_streak: int


@dataclass
class BtResult:
    mode: Mode
    days: list[str]
    metrics: BtMetrics
    trades: list[BtTrade] = field(default_factory=list)
    equity: list[dict] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def metrics(pnls: list[float]) -> BtMetrics:
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    gross_win, gross_loss = sum(wins), -sum(losses)
    eq = peak = dd = 0.0
    for p in pnls:
        eq += p
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    ws = ls = mws = mls = 0
    for p in pnls:
        if p > 0:
            ws, ls = ws + 1, 0
        else:
            ws, ls = 0, ls + 1
        mws, mls = max(mws, ws), max(mls, ls)
    n = len(pnls)
    return BtMetrics(
        trades=n, wins=len(wins), losses=len(losses),
        win_rate=round(len(wins) / n * 100, 1) if n else 0.0,
        total_pnl=round(sum(pnls)), gross_profit=round(gross_win), gross_loss=round(-gross_loss),
        avg_win=round(gross_win / len(wins)) if wins else 0.0,
        avg_loss=round(-gross_loss / len(losses)) if losses else 0.0,
        profit_factor=round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        max_drawdown=round(dd), expectancy=round(sum(pnls) / n) if n else 0.0,
        max_win_streak=mws, max_loss_streak=mls,
    )


@dataclass
class _Open:
    code: str
    name: str
    direction: str
    score: int
    triggers: list[str]
    entry_t: datetime
    entry: float
    stop: float
    tp: float
    shares: int
    slip: float


def _close(o: _Open, t: datetime, price: float, reason: str, s: Settings) -> BtTrade:
    sign = 1 if o.direction == "buy" else -1
    exit_px = price - sign * o.slip
    fees = 2 * s.fee_per_order_yen + (o.entry + exit_px) * o.shares * s.fee_rate_pct / 100
    pnl = sign * (exit_px - o.entry) * o.shares - fees
    return BtTrade(o.entry_t.date().isoformat(), o.code, o.name, o.direction, o.score, o.triggers,
                   o.entry_t.strftime("%H:%M"), o.entry, t.strftime("%H:%M"), exit_px, o.shares, reason,
                   round(pnl), int((t - o.entry_t).total_seconds() // 60))


@dataclass
class _Day:
    info: object
    bars: list[Bar]
    times: list[datetime]
    by_t: dict[datetime, Bar]
    prior: object
    daily: list[Bar]
    prev_close: float


def _grid(day: date) -> list[datetime]:
    """判定に使う時刻の並び（1分ごと＋前引け・大引けの板寄せの足）。"""
    g = session_minutes(day) + [datetime.combine(day, MORNING[1], JST), datetime.combine(day, AFTERNOON[1], JST)]
    return sorted(g)


def run_backtest(provider: MarketDataProvider, settings: Settings, mode: Mode, end: date, days: int,
                 codes: list[str] | None = None) -> BtResult:
    universe = [s for s in provider.universe() if codes is None or s.code in codes]
    session_days = trading_days_back(end, days)
    first = trading_days_back(session_days[0], PRIOR_DAYS + 1)[0]
    provider.prefetch([s.code for s in universe], first, end)
    all_trades: list[BtTrade] = []
    skipped: Counter[str] = Counter()
    halted_exit = False
    for day in session_days:
        eod = datetime.combine(day, time(23, 0), JST)
        data: dict[str, _Day] = {}
        for info in universe:
            try:
                full = sorted(provider.intraday(info.code, day, eod), key=lambda b: b.t)
                prior: list[Bar] = []
                for d in trading_days_back(previous_trading_day(day), PRIOR_DAYS):
                    prior += provider.intraday(info.code, d, eod)
                daily = provider.daily(info.code, previous_trading_day(day), 80)
            except (ProviderError, KeyError):
                skipped["データを取得できない"] += 1
                continue
            if not full or not daily:
                skipped["データ欠損"] += 1
                continue
            if has_invalid(check_bars(full, "1m", eod, daily[-1].c)):
                skipped["データ不整合"] += 1
                continue
            turnover = sum(b.c * b.v for b in daily[-20:]) / max(1, len(daily[-20:]))
            if turnover < settings.min_avg_turnover_yen:
                continue
            data[info.code] = _Day(info, full, [b.t for b in full], {b.t: b for b in full},
                                   make_prior_cache(prior), daily, daily[-1].c)
        opens: list[_Open] = []
        closed_lite: list[TradeLite] = []
        traded_today: set[str] = set()
        for t in _grid(day):
            # 1) 保有ポジションの利確・損切判定（この1分に約定がある銘柄だけ）
            for o in list(opens):
                bar = data[o.code].by_t.get(t)
                if bar is None or bar.t < o.entry_t:
                    continue
                hit_sl = bar.l <= o.stop if o.direction == "buy" else bar.h >= o.stop
                hit_tp = bar.h >= o.tp if o.direction == "buy" else bar.l <= o.tp
                res = None
                if hit_sl:
                    res = _close(o, bar.t, o.stop, "stop_loss", settings)
                elif hit_tp:
                    res = _close(o, bar.t, o.tp, "take_profit", settings)
                elif bar.t.time() >= FORCE_EXIT:
                    res = _close(o, bar.t, bar.c, "close", settings)
                if res:
                    opens.remove(o)
                    all_trades.append(res)
                    closed_lite.append(TradeLite(o.entry_t, bar.t, res.pnl))
            # 2) 5分足の確定時点で新規判定（直後の1分足の始値で約定）
            if (t.minute + 1) % 5 != 0:
                continue
            t_next = t + timedelta(minutes=1)
            if t_next.time() > LAST_ENTRY:
                continue
            lite = closed_lite + [TradeLite(o.entry_t, None, None, o.entry * o.shares) for o in opens]
            rs = risk_status(lite, settings, day)
            if not rs.allow_new:
                continue
            for code, dd in data.items():
                if code in traded_today or any(o.code == code for o in opens):
                    continue
                k = bisect_right(dd.times, t)
                if k == 0 or (t - dd.times[k - 1]) >= timedelta(minutes=STALE_MINUTES):
                    continue  # 約定が途絶えている（売買停止・閑散の可能性）
                nxt = dd.by_t.get(t_next)
                if nxt is None:
                    continue  # 直後の1分に約定がない（昼休みなど）
                f = compute_features(dd.info, dd.bars[:k], [], dd.daily, None, None, dd.prior)
                if f is None:
                    continue
                a = analyze(f, settings, mode, rs)
                if a.label == "様子見":
                    continue
                p = a.best.plan
                slip = settings.slippage_ticks * tick_size(nxt.o, dd.info.topix100)
                sign = 1 if p.direction == "buy" else -1
                fill = nxt.o + sign * slip
                lo, hi = limit_prices(dd.prev_close)
                if (sign > 0 and nxt.o >= hi) or (sign < 0 and nxt.o <= lo):
                    skipped["ストップ高・安で見送り"] += 1
                    continue
                if not (p.entry_low - slip <= fill <= p.entry_high + slip):
                    continue  # エントリー範囲外なら見送り
                opens.append(_Open(code, dd.info.name, p.direction, a.best.score, a.best.triggers, nxt.t,
                                   fill, p.stop_loss, p.take_profit, p.shares, slip))
                traded_today.add(code)
                rs = risk_status(closed_lite + [TradeLite(o.entry_t, None, None, o.entry * o.shares)
                                                for o in opens], settings, day)
                if not rs.allow_new:
                    break
        for o in opens:  # 強制決済の時刻までに約定がなかった銘柄は、最後の約定値で決済したとみなす
            last = data[o.code].bars[-1]
            if last.t.time() < FORCE_EXIT:
                halted_exit = True
            all_trades.append(_close(o, last.t, last.c, "close", settings))
    all_trades.sort(key=lambda t: (t.day, t.exit_time))
    pnls = [t.pnl for t in all_trades]
    eq, equity = 0.0, []
    for t in all_trades:
        eq += t.pnl
        equity.append({"day": t.day, "time": t.exit_time, "equity": round(eq)})
    notes = ["同じ1分足で利確と損切の両方に触れた場合は損切として計算しています",
             "ストップ高・ストップ安の価格での新規約定は見送っています（値幅の拡大などの特例は考慮していません）"]
    if halted_exit:
        notes.append("約定が途絶えたまま大引けを迎えた取引を、最後の約定値で決済したものとして計算しています")
    return BtResult(mode, [d.isoformat() for d in session_days], metrics(pnls), all_trades, equity,
                    dict(skipped), notes)
