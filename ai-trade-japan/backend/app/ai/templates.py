"""LLM を使わない（使えない）ときの説明文。すべて計算済みの値から作る。"""
from __future__ import annotations

DIR = {"buy": "買い", "sell": "売り"}


def _p(x: float) -> str:
    return f"{x:,.1f}" if x != int(x) else f"{x:,.0f}"


def explanation(a: dict) -> dict:
    b = a["best"]
    plan = b["plan"]
    d = DIR[b["direction"]]
    if a["label"] == "様子見":
        failed = [g["label"] for g in b["gates"] if not g["passed"]] + a.get("blocked_by_risk", [])
        summary = f"{a['name']}（{a['code']}）は現在「様子見」です。AIスコアは {b['score']} 点（{d}方向）です。"
        points = [f"満たしていない条件：{x}" for x in failed[:4]] or ["点数が候補の基準に届いていません"]
    else:
        summary = (f"{a['name']}（{a['code']}）は{d}の「{a['label']}」です。AIスコア {b['score']} 点。"
                   f"エントリー {_p(plan['entry_low'])}〜{_p(plan['entry_high'])}、"
                   f"利確 {_p(plan['take_profit'])}、損切 {_p(plan['stop_loss'])}。")
        points = b["reasons"][:4] or ["スコアの内訳を確認してください"]
    risks = list(plan.get("problems", []))[:2] + list(plan.get("notes", []))[:2]
    if not risks:
        risks = [f"損切 {_p(plan['stop_loss'])} に達したら計画どおり手仕舞う前提です"]
    return {"summary": summary, "points": points[:5], "risks": risks[:4]}
