"""バックテスト。

- 各5分足が確定した時点までのデータだけで判定する（先読みしない）。
- 約定は次の1分足の始値 ± スリッページ。
- 以降の1分足で利確・損切を判定。同じ足で両方に触れたら損切を優先（保守的）。
- 15:25 以降は新規なし、15:29 の足の終値で強制決済。
- 手数料・スリッページを差し引く。資金管理（1日の損失上限・同時保有・連敗停止）も適用。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta

from app.core.features import PRIOR_DAYS, compute_features, make_prior_cache
from app.core.risk import TradeLite, risk_status
from app.core.screening import analyze
from app.core.settings_model import Mode, Settings
from app.data.market import JST, previous_trading_day, tick_size, trading_days_back
from app.data.providers.base import Bar, MarketDataProvider

LAST_ENTRY = time(15, 0)
FORCE_EXIT = time(15, 29)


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
        total_pnl=round(sum(pnls)), avg_win=round(gross_win / len(wins)) if wins else 0.0,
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


def run_backtest(provider: MarketDataProvider, settings: Settings, mode: Mode, end: date, days: int,
                 codes: list[str] | None = None) -> BtResult:
    universe = [s for s in provider.universe() if codes is None or s.code in codes]
    session_days = trading_days_back(end, days)
    all_trades: list[BtTrade] = []
    for day in session_days:
        eod = datetime.combine(day, time(23, 0), JST)
        data = {}
        for info in universe:
            full = provider.intraday(info.code, day, eod)
            prior: list[Bar] = []
            d = day
            back = []
            for _ in range(PRIOR_DAYS):
                d = previous_trading_day(d)
                back.append(d)
            for d in reversed(back):
                prior += provider.intraday(info.code, d, eod)
            daily = provider.daily(info.code, previous_trading_day(day), 80)
            if full and (sum(b.c * b.v for b in daily[-20:]) / max(1, len(daily[-20:]))) >= settings.min_avg_turnover_yen:
                data[info.code] = (info, full, make_prior_cache(prior), daily)
        opens: list[_Open] = []
        closed_lite: list[TradeLite] = []
        traded_today: set[str] = set()
        n = max((len(v[1]) for v in data.values()), default=0)
        for i in range(n):
            # 1) 保有ポジションの利確・損切判定（この1分足で）
            for o in list(opens):
                bar = data[o.code][1][i]
                if bar.t < o.entry_t:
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
            # 2) 5分足の確定時点で新規判定（次の1分足の始値で約定）
            any_bars = next(iter(data.values()))[1] if data else []
            if i >= len(any_bars) - 1:
                continue
            t_next = any_bars[i + 1].t
            if (any_bars[i].t.minute + 1) % 5 != 0 or t_next.time() > LAST_ENTRY:
                continue
            lite = closed_lite + [TradeLite(o.entry_t, None, None, o.entry * o.shares) for o in opens]
            rs = risk_status(lite, settings, day)
            if not rs.allow_new:
                continue
            for code, (info, full, prior, daily) in data.items():
                if code in traded_today or any(o.code == code for o in opens):
                    continue
                f = compute_features(info, full[:i + 1], [], daily, None, None, prior)
                if f is None:
                    continue
                a = analyze(f, settings, mode, rs)
                if a.label == "様子見":
                    continue
                p = a.best.plan
                nxt = full[i + 1]
                slip = settings.slippage_ticks * tick_size(nxt.o, info.topix100)
                sign = 1 if p.direction == "buy" else -1
                fill = nxt.o + sign * slip
                if not (p.entry_low - slip <= fill <= p.entry_high + slip):
                    continue  # エントリー範囲外なら見送り
                opens.append(_Open(code, info.name, p.direction, a.best.score, a.best.triggers, nxt.t,
                                   fill, p.stop_loss, p.take_profit, p.shares, slip))
                traded_today.add(code)
                rs = risk_status(closed_lite + [TradeLite(o.entry_t, None, None, o.entry * o.shares)
                                                for o in opens], settings, day)
                if not rs.allow_new:
                    break
        for o in opens:  # 念のため残りを大引けで決済
            last = data[o.code][1][-1]
            all_trades.append(_close(o, last.t, last.c, "close", settings))
    all_trades.sort(key=lambda t: (t.day, t.exit_time))
    pnls = [t.pnl for t in all_trades]
    eq, equity = 0.0, []
    for t in all_trades:
        eq += t.pnl
        equity.append({"day": t.day, "time": t.exit_time, "equity": round(eq)})
    return BtResult(mode, [d.isoformat() for d in session_days], metrics(pnls), all_trades, equity)
