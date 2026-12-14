"""予測モデルと時系列検証。

- モデル：ロジスティック回帰（基準）・ランダムフォレスト・LightGBM。上昇確率（分類）と予測収益率（回帰）を別に学習する。
- 検証：日付で区切ったウォークフォワード（拡張窓）。学習期間と評価期間の間に予測期間ぶんの空白（embargo）を置く。
- 最終評価期間（holdout）は学習・モデル選択に使わず、最後に一度だけ評価する。
- 成績は必ず評価期間（学習に使っていない期間）のもの。
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np

warnings.filterwarnings("ignore", message=".*X does not have valid feature names.*")

MODEL_KINDS = ["lr", "rf", "lgbm"]
MODEL_LABELS = {"lr": "ロジスティック回帰（基準）", "rf": "ランダムフォレスト", "lgbm": "LightGBM",
                "aitj": "AITJ（構成要素の加重和）"}


def make_model(kind: str, task: str, seed: int = 0):
    """task: clf（上昇確率）/ reg（収益率）。"""
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    if kind == "lr":
        est = LogisticRegression(alpha=20.0, max_iter=500) if task == "clf" else Ridge(alpha=50.0)
        return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(), est)
    if kind == "rf":
        from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
        cls = RandomForestClassifier if task == "clf" else RandomForestRegressor
        est = cls(n_estimators=120, max_depth=6, min_samples_leaf=50, max_samples=0.5, max_features=0.4,
                  n_jobs=-1, random_state=seed)
        return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), est)
    if kind == "lgbm":
        import lightgbm as lgb
        cls = lgb.LGBMClassifier if task == "clf" else lgb.LGBMRegressor
        return cls(n_estimators=150, learning_rate=0.03, num_leaves=15, min_child_samples=100, subsample=0.8,
                   subsample_freq=1, colsample_bytree=0.7, reg_lambda=5.0, random_state=seed, verbose=-1, n_jobs=2)
    raise ValueError(kind)


def predict_proba(model, X: np.ndarray) -> np.ndarray:
    return model.predict_proba(X)[:, 1]


def feature_importance(model, names: list[str]) -> dict[str, float]:
    """重要度（合計1に正規化）。LR は標準化後の係数の絶対値、木は分割による不純度の減少量。

    重要度は「モデルがどの入力に反応したか」であり、値動きの原因（因果）ではない。
    """
    est = model.steps[-1][1] if hasattr(model, "steps") else model
    if hasattr(est, "coef_"):
        imp = np.abs(np.ravel(est.coef_))
    elif hasattr(est, "feature_importances_"):
        imp = np.asarray(est.feature_importances_, dtype=float)
    else:
        return {}
    s = imp.sum()
    if s <= 0:
        return {n: 0.0 for n in names}
    return {n: float(v / s) for n, v in zip(names, imp)}


def contributions(model, kind: str, x: np.ndarray, names: list[str]) -> dict[str, float] | None:
    """1件の予測に対する各特徴量の寄与（対数オッズ）。LR は 係数×標準化値、LightGBM は pred_contrib（SHAP 相当）。"""
    x = x.reshape(1, -1)
    if kind == "lr":
        imp, sc, lr = model.steps[0][1], model.steps[1][1], model.steps[2][1]
        z = sc.transform(imp.transform(x))[0]
        return {n: float(c * v) for n, c, v in zip(names, np.ravel(lr.coef_), z)}
    if kind == "lgbm":
        c = model.predict(x, pred_contrib=True)[0]
        return {n: float(v) for n, v in zip(names, c[:-1])}
    return None


# ---- 分割 ----
@dataclass(frozen=True)
class Split:
    train_days: tuple[int, int]  # [from, to]（日付の序数）
    test_days: tuple[int, int]


def walk_forward(days: np.ndarray, n_folds: int, holdout_frac: float, embargo: int,
                 min_train: int) -> tuple[list[Split], tuple[int, int] | None, tuple[int, int] | None]:
    """日付の一覧から、検証用の分割（拡張窓）と最終評価期間を作る。

    戻り値：(分割の一覧, 開発期間 [from, to], 最終評価期間 [from, to])。
    embargo：学習期間の終わりと評価期間の始まりの間に空ける営業日数（目的変数の期間が重ならないように）。
    """
    u = np.unique(days)
    if len(u) < min_train + 5:
        return [], None, None
    n_hold = max(5, int(len(u) * holdout_frac))
    dev, hold = u[:-n_hold - embargo], u[-n_hold:]
    if len(dev) < min_train + 5:
        return [], None, (int(hold[0]), int(hold[-1]))
    rest = dev[min_train:]
    blocks = np.array_split(rest, n_folds)
    splits = []
    for blk in blocks:
        if len(blk) == 0:
            continue
        first = np.searchsorted(dev, blk[0])
        train_end = first - 1 - embargo
        if train_end < min_train - 1:
            continue
        splits.append(Split((int(dev[0]), int(dev[train_end])), (int(blk[0]), int(blk[-1]))))
    return splits, (int(dev[0]), int(dev[-1])), (int(hold[0]), int(hold[-1]))


def in_range(days: np.ndarray, r: tuple[int, int]) -> np.ndarray:
    return (days >= r[0]) & (days <= r[1])


# ---- 評価指標 ----
def auc(y: np.ndarray, p: np.ndarray) -> float | None:
    pos = y == 1
    n1, n0 = int(pos.sum()), int((~pos).sum())
    if n1 == 0 or n0 == 0:
        return None
    order = np.argsort(p, kind="mergesort")
    ranks = np.empty(len(p))
    ranks[order] = np.arange(1, len(p) + 1)
    # 同順位は平均順位
    _, inv, cnt = np.unique(p, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, weights=ranks)
    ranks = (sums / cnt)[inv]
    return float((ranks[pos].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def spearman(a: np.ndarray, b: np.ndarray) -> float | None:
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 10:
        return None
    ra = np.argsort(np.argsort(a[m]))
    rb = np.argsort(np.argsort(b[m]))
    if ra.std() == 0 or rb.std() == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def reliability(y: np.ndarray, p: np.ndarray, bins: int = 10) -> tuple[list[dict], float]:
    """確率の較正（予測確率の区間ごとの実際の上昇率）と ECE。"""
    edges = np.linspace(0, 1, bins + 1)
    rows, ece = [], 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (p >= lo) & (p < hi if hi < 1 else p <= hi)
        if m.sum() == 0:
            continue
        rows.append({"lo": round(lo, 2), "hi": round(hi, 2), "n": int(m.sum()),
                     "pred": round(float(p[m].mean()), 4), "actual": round(float(y[m].mean()), 4)})
        ece += m.sum() / len(p) * abs(p[m].mean() - y[m].mean())
    return rows, float(ece)


@dataclass
class TradeSim:
    trades: int
    win_rate: float | None
    expectancy: float | None  # 1回あたりの平均（対数収益率、コスト控除後）
    profit_factor: float | None
    max_dd: float  # 累積の最大ドローダウン（対数収益率の合計ベース）
    total: float


def trade_sim(r: np.ndarray, p: np.ndarray, t: np.ndarray, shortable: np.ndarray, threshold: float,
              cost_bps: float) -> TradeSim:
    """p ≥ 0.5+θ で買い、p ≤ 0.5−θ で売り（空売りできる銘柄だけ）として、コスト控除後の成績。

    1回1単位の単純合計（同時刻の複数銘柄も順に並べて合計）。資金管理・約定の可否は考えない研究用の目安。
    """
    pos = np.where(p >= 0.5 + threshold, 1.0, np.where((p <= 0.5 - threshold) & shortable, -1.0, 0.0))
    m = pos != 0
    if m.sum() == 0:
        return TradeSim(0, None, None, None, 0.0, 0.0)
    order = np.argsort(t[m], kind="mergesort")
    net = (pos[m] * r[m] - cost_bps / 1e4)[order]
    wins, losses = net[net > 0].sum(), -net[net < 0].sum()
    eq = np.cumsum(net)
    dd = float((np.maximum.accumulate(np.concatenate([[0.0], eq])) - np.concatenate([[0.0], eq])).max())
    return TradeSim(int(m.sum()), float((net > 0).mean()), float(net.mean()),
                    float(wins / losses) if losses > 0 else None, dd, float(eq[-1]))


def classification_metrics(r: np.ndarray, p: np.ndarray) -> dict:
    y = (r > 0).astype(int)
    p = np.clip(p, 1e-6, 1 - 1e-6)
    rel, ece = reliability(y, p)
    return {"n": int(len(y)), "auc": auc(y, p), "hit": float(((p >= 0.5) == (y == 1)).mean()) if len(y) else None,
            "base_up": float(y.mean()) if len(y) else None,
            "brier": float(np.mean((p - y) ** 2)) if len(y) else None,
            "logloss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))) if len(y) else None,
            "ece": ece, "reliability": rel}


def regression_metrics(r: np.ndarray, rhat: np.ndarray) -> dict:
    e = rhat - r
    return {"rmse": float(np.sqrt(np.mean(e ** 2))), "mae": float(np.mean(np.abs(e))),
            "rmse_zero": float(np.sqrt(np.mean(r ** 2))),  # 「変化なし」と予測した場合
            "ic": spearman(rhat, r)}


def auc_ci(r: np.ndarray, p: np.ndarray, days: np.ndarray, n_boot: int = 400, seed: int = 0,
           tail: float = 0.025) -> tuple[float, float] | None:
    """AUC の信頼区間（下側 tail・上側 tail の分位点）。日単位のブロック・ブートストラップ
    （同じ日の行は相関するため日ごとにまとめて抜き出す）。"""
    u = np.unique(days)
    if len(u) < 5:
        return None
    y = (r > 0).astype(int)
    groups = [np.where(days == d)[0] for d in u]
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n_boot):
        idx = np.concatenate([groups[i] for i in rng.integers(0, len(u), len(u))])
        a = auc(y[idx], p[idx])
        if a is not None:
            vals.append(a)
    if len(vals) < n_boot // 2:
        return None
    return float(np.quantile(vals, tail)), float(np.quantile(vals, 1 - tail))


def fmt(x: float | None, nd: int = 4) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), nd)
