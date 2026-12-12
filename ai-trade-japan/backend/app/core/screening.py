"""AI 銘柄選定：全銘柄を判定し、条件を満たすものを点数順に最大10件。"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime

from app.core.features import Features, load_features
from app.core.planner import Plan, make_plan
from app.core.risk import RiskStatus
from app.core.scoring import (
    COMPONENT_NAMES, MAX, TRIGGER_NAMES, Direction, Gate, Label, ScoreResult, evaluate_gates,
    label_for, score,
)
from app.core.settings_model import Mode, Settings
from app.data.market import latest_session_date
from app.data.providers.base import MarketDataProvider


@dataclass
class SideAnalysis:
    direction: Direction
    score: int
    components: dict[str, float]
    reasons: list[str]
    triggers: list[str]
    gates: list[Gate]
    label: Label
    plan: Plan

    def to_dict(self) -> dict:
        d = asdict(self)
        d["plan"] = self.plan.to_dict()
        d["components"] = [
            {"key": k, "name": COMPONENT_NAMES[k], "score": round(v, 1), "max": MAX[k]}
            for k, v in self.components.items()
        ]
        d["triggers"] = [{"key": t, "name": TRIGGER_NAMES[t]} for t in self.triggers]
        return d


@dataclass
class Analysis:
    features: Features
    mode: Mode
    best: SideAnalysis
    other: SideAnalysis
    blocked_by_risk: list[str] = field(default_factory=list)
    data_state: str = "sample"  # realtime / delayed / sample / stale など（app.data.store.StockQuality）
    blocked_by_data: list[str] = field(default_factory=list)

    @property
    def label(self) -> Label:
        return "様子見" if self.blocked_by_risk or self.blocked_by_data else self.best.label

    @property
    def reference_only(self) -> bool:
        """遅延データ：エントリー価格・条件成立を保証しない参考表示。"""
        return self.data_state == "delayed"

    def to_dict(self) -> dict:
        return {
            "code": self.features.code, "name": self.features.name, "market": self.features.market,
            "shortable": self.features.shortable, "mode": self.mode, "label": self.label,
            "direction": self.best.direction, "score": self.best.score,
            "features": self.features.to_dict(), "best": self.best.to_dict(), "other": self.other.to_dict(),
            "blocked_by_risk": self.blocked_by_risk, "blocked_by_data": self.blocked_by_data,
            "data_state": self.data_state, "reference_only": self.reference_only,
        }


def _side(f: Features, direction: Direction, settings: Settings, mode: Mode,
          capital_available: float | None) -> SideAnalysis:
    res: ScoreResult = score(f, direction, settings)
    plan = make_plan(f, direction, settings, capital_available)
    gates = evaluate_gates(f, res, settings, mode, plan.rr_net)
    if plan.shares < 100:
        gates.append(Gate("shares", "100株以上を確保できる", False))
    return SideAnalysis(direction, res.total, res.components, res.reasons, res.triggers, gates,
                        label_for(res.total, gates, settings, mode), plan)


_RANK = {"強い候補": 2, "候補": 1, "様子見": 0}


def analyze(f: Features, settings: Settings, mode: Mode, risk: RiskStatus | None = None) -> Analysis:
    cap = risk.capital_available if risk else None
    buy = _side(f, "buy", settings, mode, cap)
    sell = _side(f, "sell", settings, mode, cap)
    # 判定ラベルが良い方、同じなら点数が高い方。空売りできない銘柄の売りは採用しない
    sides = [buy, sell] if f.shortable else [buy]
    best = max(sides, key=lambda x: (_RANK[x.label], x.score))
    other = sell if best is buy else buy
    blocked = list(risk.reasons) if risk and not risk.allow_new else []
    return Analysis(f, mode, best, other, blocked)


@dataclass
class ScreeningResult:
    as_of: datetime | None
    mode: Mode
    candidates: list[Analysis]
    watch: list[Analysis]
    excluded: dict[str, int]
    scanned: int

    def to_dict(self) -> dict:
        return {
            "as_of": self.as_of.isoformat() if self.as_of else None, "mode": self.mode,
            "candidates": [summary(a, i + 1) for i, a in enumerate(self.candidates)],
            "watch": [summary(a, None) for a in self.watch],
            "excluded": self.excluded, "scanned": self.scanned,
        }


def summary(a: Analysis, rank: int | None) -> dict:
    f, b = a.features, a.best
    return {
        "rank": rank, "code": f.code, "name": f.name, "market": f.market, "price": f.price,
        "change": round(f.change, 2), "change_pct": round(f.change_pct, 2), "volume": f.volume,
        "turnover": round(f.turnover), "score": b.score, "label": a.label, "direction": b.direction,
        "entry_low": b.plan.entry_low, "entry_high": b.plan.entry_high,
        "take_profit": b.plan.take_profit, "stop_loss": b.plan.stop_loss, "shares": b.plan.shares,
        "rr": b.plan.rr_net, "reasons": b.reasons[:4],
        "triggers": [TRIGGER_NAMES[t] for t in b.triggers],
        "failed_gates": [g.label for g in b.gates if not g.passed] + a.blocked_by_risk + a.blocked_by_data,
        "as_of": f.as_of.isoformat(), "data_state": a.data_state, "reference_only": a.reference_only,
    }


# データ状態ごとの扱い（新規候補を出さない状態と、画面に出す除外理由）
EXCLUDE_REASON = {
    "error": "取得エラー", "invalid": "データ不整合", "stale": "データが古い", "daily": "日足のみ",
    "eod_minute": "日次更新データのみ（リアルタイムではない）", "insufficient": "データ不足", "none": "未取得",
}
SCREENABLE_STATES = ("realtime", "delayed", "sample")  # これ以外（状態不明を含む）は候補を出さない


def screen(provider: MarketDataProvider, settings: Settings, mode: Mode, now: datetime,
           risk: RiskStatus | None = None, qualities: dict | None = None) -> ScreeningResult:
    """qualities（銘柄コード → StockQuality）が渡されたら、データ状態で判定の可否を決める。"""
    session = latest_session_date(now)
    excluded: Counter[str] = Counter()
    analyses: list[Analysis] = []
    as_of = None
    universe = provider.universe()
    for info in universe:
        state = qualities[info.code].state if qualities and info.code in qualities else "sample"
        if state not in SCREENABLE_STATES:
            excluded[EXCLUDE_REASON.get(state, "データ状態が不明")] += 1
            continue
        if state == "delayed" and settings.delayed_policy == "exclude":
            excluded["遅延データ"] += 1
            continue
        f = load_features(provider, info, session, now)
        if f is None:
            excluded["データ不足"] += 1
            continue
        if (f.avg_turnover_20d or 0) < settings.min_avg_turnover_yen:
            excluded["流動性不足"] += 1
            continue
        as_of = max(as_of, f.as_of) if as_of else f.as_of
        a = analyze(f, settings, mode, risk)
        a.data_state = state
        analyses.append(a)
    ranked = sorted(analyses, key=lambda a: (_RANK[a.label], a.best.score), reverse=True)
    candidates = [a for a in ranked if a.label != "様子見"][: settings.max_candidates]
    watch = [a for a in ranked if a.label == "様子見"][:5]
    return ScreeningResult(as_of, mode, candidates, watch, dict(excluded), len(universe))
