"""AI反省会の集計と改善提案。提案は保存するだけで、設定は利用者が承認したときだけ変わる。"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

from app.core.settings_model import Settings

MIN_SAMPLES = 5  # これより少ない分類では提案しない


@dataclass
class ClosedTrade:
    direction: str
    mode: str
    pnl: float
    exit_reason: str  # take_profit / stop_loss / manual / close
    hold_minutes: int | None
    hour: int
    triggers: list[str] = field(default_factory=list)
    entry_price: float | None = None
    planned_low: float | None = None
    planned_high: float | None = None
    score: int | None = None


@dataclass
class Proposal:
    key: str
    current_value: float
    proposed_value: float
    reason: str


def _group(trades: list[ClosedTrade], key) -> dict[str, dict]:
    g: dict[str, list[float]] = defaultdict(list)
    for t in trades:
        for k in key(t):
            g[k].append(t.pnl)
    return {k: {"n": len(v), "win_rate": round(sum(p > 0 for p in v) / len(v) * 100, 1),
                "pnl": round(sum(v)), "avg": round(sum(v) / len(v))} for k, v in g.items()}


def review_stats(trades: list[ClosedTrade]) -> dict:
    n = len(trades)
    if n == 0:
        return {"n": 0}
    wins = [t for t in trades if t.pnl > 0]
    in_range = [t for t in trades if t.entry_price is not None and t.planned_low is not None
                and t.planned_high is not None]
    accurate = [t for t in in_range if t.planned_low <= t.entry_price <= t.planned_high]
    tp = [t for t in trades if t.exit_reason == "take_profit"]
    sl = [t for t in trades if t.exit_reason == "stop_loss"]
    holds_w = [t.hold_minutes for t in wins if t.hold_minutes is not None]
    holds_l = [t.hold_minutes for t in trades if t.pnl <= 0 and t.hold_minutes is not None]
    return {
        "n": n,
        "win_rate": round(len(wins) / n * 100, 1),
        "total_pnl": round(sum(t.pnl for t in trades)),
        "by_mode": _group(trades, lambda t: [t.mode]),
        "by_direction": _group(trades, lambda t: [t.direction]),
        "by_trigger": _group(trades, lambda t: t.triggers or ["なし"]),
        "by_hour": _group(trades, lambda t: [f"{t.hour}時台"]),
        "by_score": _group(trades, lambda t: [] if t.score is None else
                           ["85以上" if t.score >= 85 else "75〜84" if t.score >= 75 else
                            "65〜74" if t.score >= 65 else "64以下"]),
        "entry_accuracy": round(len(accurate) / len(in_range) * 100, 1) if in_range else None,
        "take_profit_rate": round(len(tp) / n * 100, 1),
        "stop_loss_rate": round(len(sl) / n * 100, 1),
        "avg_hold_win": round(sum(holds_w) / len(holds_w)) if holds_w else None,
        "avg_hold_loss": round(sum(holds_l) / len(holds_l)) if holds_l else None,
        "win_patterns": _top(_group(trades, lambda t: t.triggers or ["なし"]), best=True),
        "loss_patterns": _top(_group(trades, lambda t: t.triggers or ["なし"]), best=False),
    }


def _top(groups: dict[str, dict], best: bool) -> list[str]:
    items = [(k, v) for k, v in groups.items() if v["n"] >= 3]
    items.sort(key=lambda kv: kv[1]["win_rate"], reverse=best)
    return [f"{k}（{v['n']}回・勝率{v['win_rate']}%）" for k, v in items[:3]]


def propose(stats: dict, settings: Settings) -> list[Proposal]:
    out: list[Proposal] = []
    if stats.get("n", 0) < MIN_SAMPLES:
        return out
    for mode, strong_key, cand_key in (("cautious", "cautious_strong", "cautious_candidate"),
                                       ("aggressive", "aggressive_strong", "aggressive_candidate")):
        g = stats["by_mode"].get(mode)
        if g and g["n"] >= MIN_SAMPLES and g["win_rate"] < 40:
            cur = getattr(settings, cand_key)
            new = min(cur + 5, getattr(settings, strong_key))
            if new != cur:
                label = "慎重" if mode == "cautious" else "積極"
                out.append(Proposal(cand_key, cur, new,
                                    f"{label}モードの勝率が {g['win_rate']}%（{g['n']}回）と低いため、"
                                    f"「候補」の点数を {cur} → {new} に上げて絞り込む"))
    if stats["stop_loss_rate"] >= 60 and stats["n"] >= MIN_SAMPLES:
        cur = settings.min_rr
        if cur < 2.0:
            out.append(Proposal("min_rr", cur, round(min(cur + 0.25, 2.0), 2),
                                f"損切で終わった取引が {stats['stop_loss_rate']}% と多いため、"
                                f"必要なリスクリワードを 1:{cur:g} → 1:{min(cur + 0.25, 2.0):g} に上げる"))
    acc = stats.get("entry_accuracy")
    if acc is not None and acc < 50 and stats["n"] >= MIN_SAMPLES:
        cur = settings.slippage_ticks
        if cur < 3:
            out.append(Proposal("slippage_ticks", cur, cur + 1,
                                f"計画したエントリー範囲内で約定した割合が {acc}% と低いため、"
                                f"見込むスリッページを {cur} → {cur + 1} 呼値に増やす"))
    return out


def template_narrative(stats: dict) -> str:
    if stats.get("n", 0) == 0:
        return "決済済みの取引がまだありません。取引を記録すると集計できます。"
    parts = [f"決済済み {stats['n']} 件、勝率 {stats['win_rate']}%、損益合計 {stats['total_pnl']:,} 円です。"]
    if stats["win_patterns"]:
        parts.append("勝ちやすかった型：" + "、".join(stats["win_patterns"]) + "。")
    if stats["loss_patterns"]:
        parts.append("負けやすかった型：" + "、".join(stats["loss_patterns"]) + "。")
    parts.append(f"利確で終わった割合 {stats['take_profit_rate']}%、損切 {stats['stop_loss_rate']}%。")
    if stats.get("entry_accuracy") is not None:
        parts.append(f"計画したエントリー範囲内で約定した割合は {stats['entry_accuracy']}% です。")
    if stats.get("avg_hold_win") is not None and stats.get("avg_hold_loss") is not None:
        parts.append(f"平均保有時間は勝ち {stats['avg_hold_win']} 分、負け {stats['avg_hold_loss']} 分です。")
    if stats["n"] < MIN_SAMPLES:
        parts.append(f"件数が {MIN_SAMPLES} 件未満のため、設定変更の提案は行いません。")
    return "".join(parts)


def proposals_to_dicts(ps: list[Proposal]) -> list[dict]:
    return [asdict(p) for p in ps]
