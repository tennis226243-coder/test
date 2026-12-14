"""独自指標（研究仮説）と AITJ 統合スコア。

どれも「有効だと検証されたもの」ではなく、研究エンジンで既存モデルと比較して評価する仮説。
入力データがないものは推測で埋めず None（未取得）を返す。
SPDI・MAAI の計算式は featureset.py（特徴量として使うため）にある。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# ---- DFI（データ信頼度。予測の方向ではなく、予測を使ってよいかの判断に使う）----
# 鮮度 F：データの状態ごとの値。sample は「合成データとして一貫している」という意味で 1 だが、別途サンプル表示する
FRESHNESS = {"realtime": 1.0, "delayed": 0.85, "sample": 1.0, "eod_minute": 0.3, "daily": 0.2,
             "stale": 0.0, "error": 0.0, "invalid": 0.0, "insufficient": 0.0, "none": 0.0}
DFI_MIN = 60  # これ未満なら予測を出さない


@dataclass
class DFI:
    value: float | None
    freshness: float
    quality: float
    consistency: float | None
    source: float
    notes: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.value is not None and self.value >= DFI_MIN

    def to_dict(self) -> dict:
        return {"value": None if self.value is None else round(self.value, 1), "freshness": round(self.freshness, 2),
                "quality": round(self.quality, 2),
                "consistency": None if self.consistency is None else round(self.consistency, 2),
                "source": round(self.source, 2), "usable": self.usable, "min": DFI_MIN, "notes": self.notes}


def dfi(state: str, missing_rate: float, issues: int, cross_source_diff: float | None,
        source_success_rate: float | None, is_sample: bool) -> DFI:
    """DFI = 100 × (0.35F + 0.30Q + 0.20C + 0.15S)。

    F 鮮度（データの状態）、Q 完全性（1 − 欠損率、検査で問題があれば 0.5 倍）、
    C 提供元間の一致（比較できないときは 0.5 とし「未検証」と記録）、S 取得の成功率（記録がなければ 0.5）。
    """
    notes: list[str] = []
    f = FRESHNESS.get(state, 0.0)
    q = max(0.0, 1.0 - missing_rate) * (0.5 if issues else 1.0)
    if cross_source_diff is None:
        c_val = 0.5
        notes.append("提供元間の比較は未検証（提供元が1つのため）")
        c_out = None
    else:
        c_val = float(max(0.0, 1.0 - cross_source_diff / 0.01))  # 1% ずれたら 0
        c_out = c_val
    if source_success_rate is None:
        s = 0.5
        notes.append("取得成功率の記録なし")
    else:
        s = source_success_rate
    if is_sample:
        notes.append("サンプル（合成データ）。実際の株価ではありません")
    v = 100 * (0.35 * f + 0.30 * q + 0.20 * c_val + 0.15 * s)
    return DFI(v, f, q, c_out, s, notes)


# ---- EII（経済影響指数）----
EII_WEIGHTS = {"M": 0.30, "I": 0.40, "R": 0.20, "C": 0.10}


def eii(m: float | None, i: float | None, r: float | None, c: float | None) -> dict:
    """EII = 0.30M + 0.40I + 0.20R + 0.10C（各 −100〜+100）。1つでも未取得なら値は None。"""
    parts = {"M": m, "I": i, "R": r, "C": c}
    missing = [k for k, v in parts.items() if v is None]
    value = None if missing else sum(EII_WEIGHTS[k] * float(np.clip(v, -100, 100)) for k, v in parts.items())
    return {"value": value, "parts": parts, "missing": missing}


# ---- RISI（地域・産業ショック指数）----
def risi(exposure: dict[str, float], shock: dict[str, float], sensitivity: dict[str, float]) -> dict:
    """RISI = Σ_r (エクスポージャー_r × ショック_r × 感応度_r)。

    3つのどれかが欠けている地域は計算に入れない（0 とみなさない）。1地域も計算できなければ None。
    """
    used, skipped, total = [], [], 0.0
    for r, e in exposure.items():
        if r in shock and r in sensitivity:
            total += e * shock[r] * sensitivity[r]
            used.append(r)
        else:
            skipped.append(r)
    return {"value": total if used else None, "regions": used, "skipped": skipped}


def regional_score(exposure: dict[str, float], econ_change: dict[str, float]) -> float | None:
    """RegionalScore = Σ Exposure(r) × EconomicChange(r)。どちらかがない地域は除く。全部なければ None。"""
    keys = [r for r in exposure if r in econ_change]
    if not keys:
        return None
    return float(sum(exposure[r] * econ_change[r] for r in keys))


# ---- AITJ 統合スコア ----
COMPONENTS = ["T", "M", "I", "R", "S", "F", "N"]
COMPONENT_LABELS = {"T": "テクニカル", "M": "経済・市場", "I": "産業・相対", "R": "地域",
                    "S": "需給", "F": "企業", "N": "ニュース"}
INITIAL_WEIGHTS = {"T": 0.30, "S": 0.20, "I": 0.15, "M": 0.12, "F": 0.10, "N": 0.08, "R": 0.05}


def aitj(scores: dict[str, float | None], weights: dict[str, float] | None = None) -> dict:
    """AITJ = Σ w_k X_k（X_k は −100〜+100 に標準化した構成要素スコア）。

    未取得（None）の構成要素は 0 とはみなさず、計算から外して残りの重みを按分する。
    外した重みの割合は coverage（カバー率）として必ず表示する。
    """
    w = weights or INITIAL_WEIGHTS
    avail = {k: v for k, v in scores.items() if v is not None and k in w}
    covered = sum(w[k] for k in avail)
    total_w = sum(w.values())
    value = None if covered <= 0 else sum(w[k] * float(np.clip(v, -100, 100)) for k, v in avail.items()) / covered
    return {"value": value, "coverage": covered / total_w if total_w else 0.0,
            "components": {k: {"label": COMPONENT_LABELS[k], "score": scores.get(k), "weight": w.get(k, 0.0)}
                           for k in COMPONENTS},
            "missing": [k for k in COMPONENTS if scores.get(k) is None]}
