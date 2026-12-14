"""LLM の出力を画面に出す前に検証する。"""
from __future__ import annotations

import re
from collections.abc import Iterable

from pydantic import BaseModel, Field, ValidationError, field_validator

FORBIDDEN = ["必ず", "確実", "絶対", "保証", "間違いなく", "損しない", "儲かる", "勝てる"]
# 指標名・時間足などで文中に出てよい数
STRUCTURAL = {1, 2, 3, 5, 9, 12, 14, 15, 20, 25, 26, 30, 75, 100}
NUM_RE = re.compile(r"(?<![A-Za-z])[-+]?\d[\d,]*(?:\.\d+)?")


class Explanation(BaseModel):
    summary: str = Field(min_length=1, max_length=240)
    points: list[str] = Field(min_length=1, max_length=5)
    risks: list[str] = Field(default_factory=list, max_length=4)

    @field_validator("points", "risks")
    @classmethod
    def _len(cls, v: list[str]) -> list[str]:
        for s in v:
            if not s or len(s) > 160:
                raise ValueError("各項目は1〜160文字にしてください")
        return v

    def texts(self) -> list[str]:
        return [self.summary, *self.points, *self.risks]


class ReviewNarrative(BaseModel):
    narrative: str = Field(min_length=1, max_length=1200)

    def texts(self) -> list[str]:
        return [self.narrative]


def numbers_in(text: str) -> list[float]:
    out = []
    for m in NUM_RE.findall(text):
        try:
            out.append(float(m.replace(",", "")))
        except ValueError:
            continue
    return out


def collect_numbers(obj) -> set[float]:
    """入力データに含まれる数値をすべて集める（丸め違いも許すため複数の形で）。"""
    found: set[float] = set()

    def walk(x):
        if isinstance(x, bool) or x is None:
            return
        if isinstance(x, (int, float)):
            v = float(x)
            found.update({v, round(v), round(v, 1), round(v, 2), abs(v), round(abs(v)), round(abs(v), 1)})
        elif isinstance(x, str):
            for n in numbers_in(x):
                found.update({n, abs(n)})
        elif isinstance(x, dict):
            for y in x.values():
                walk(y)
        elif isinstance(x, (list, tuple)):
            for y in x:
                walk(y)

    walk(obj)
    return found


def _allowed(n: float, allowed: set[float]) -> bool:
    if abs(n) in STRUCTURAL or n in STRUCTURAL:
        return True
    for a in allowed:
        if a == 0:
            if n == 0:
                return True
            continue
        if abs(abs(n) - abs(a)) <= max(0.005 * abs(a), 0.051):
            return True
    return False


def check_texts(texts: Iterable[str], facts: dict, direction: str | None = None) -> list[str]:
    """問題点の一覧（空なら合格）。"""
    problems: list[str] = []
    allowed = collect_numbers(facts)
    for t in texts:
        for w in FORBIDDEN:
            if w in t:
                problems.append(f"断定的な表現「{w}」を含みます")
        for n in numbers_in(t):
            if not _allowed(n, allowed):
                problems.append(f"入力にない数値 {n:g} を含みます")
        if direction == "buy" and re.search(r"空売り|売り候補|売りを(推奨|検討)", t):
            problems.append("買い判定なのに売りを勧めています")
        if direction == "sell" and re.search(r"買い候補|買いを(推奨|検討)", t):
            problems.append("売り判定なのに買いを勧めています")
    return problems


def parse_explanation(raw: dict) -> Explanation | None:
    try:
        return Explanation.model_validate(raw)
    except ValidationError:
        return None


def parse_review(raw: dict) -> ReviewNarrative | None:
    try:
        return ReviewNarrative.model_validate(raw)
    except ValidationError:
        return None
