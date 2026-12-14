"""研究エンジン：指標の測定 → 相関の確認 → 候補の作成 → 時系列検証 → 既存モデルとの比較 → 判定 → 報告。

- 本番（画面の予測）の設定は変えない。結果は「提案」として保存し、採用はユーザーの承認が必要。
- 候補の選択は開発期間のウォークフォワードの成績だけで行い、最終評価期間は最後に一度だけ使う。
"""
from __future__ import annotations

import logging
import time as _time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta

import numpy as np

from app.core.features import PRIOR_DAYS, compute_features
from app.core.screening import analyze
from app.core.settings_model import Settings
from app.data.market import JST, previous_trading_day, trading_days_back
from app.data.providers.base import MarketDataProvider, ProviderError
from app.research import dataset as dsm
from app.research import featureset as fs
from app.research import modeling as md
from app.research.indices import COMPONENT_LABELS, INITIAL_WEIGHTS, aitj

log = logging.getLogger(__name__)

DISCLAIMERS = [
    "成績はすべて、学習に使っていない期間（ウォークフォワードの評価期間と最終評価期間）のものです。",
    "特徴量の重要度・寄与は、モデルがどの入力に反応したかを示すもので、値動きの原因（因果）ではありません。",
    "取引シミュレーションは1回1単位の単純合計で、資金管理・約定できるかどうかは考えていない研究用の目安です。",
]
SAMPLE_DISCLAIMER = ("サンプル（合成データ）での結果です。実際の株価ではなく、実際の成績を表しません。"
                     "サンプルは日中の値動きに型（上昇・下落・反転など）を持たせて作っているため、"
                     "日中の予測は実データより簡単になり、正解率が高く出ます。"
                     "また銘柄・指数・業種の値動きは互いに独立に作っているため、相対強度・業種連動の評価には意味がありません。")


@dataclass
class ResearchParams:
    end: date | None = None  # 最終日（None なら直近の営業日の前日）
    intraday_days: int = 60
    daily_days: int = 250
    step: int = 3
    n_folds: int = 4
    holdout_frac: float = 0.25
    cost_bps: float = 10.0  # 往復の手数料＋スリッページ（bp）
    latency_bps: float = 5.0  # 発注の遅れによる不利な約定の目安（bp）
    threshold: float = 0.05  # 確率が 0.5±θ を超えたときだけ取引する
    codes: list[str] | None = None
    horizons: list[str] = field(default_factory=lambda: list(dsm.HORIZONS))
    existing_samples: int = 400  # 既存の100点スコアと比べる時点の数（日中の予測期間ごと）
    models: list[str] = field(default_factory=lambda: list(md.MODEL_KINDS))


# ---- 特徴量の組み合わせ ----
def feature_sets(scope: str) -> dict[str, list[str]]:
    defs = fs.INTRADAY_FEATURES if scope == "intraday" else fs.DAILY_FEATURES
    all_ = [f.name for f in defs]
    return {
        "all": all_,
        "technical": [f.name for f in defs if f.component == "T"],
        "no_proprietary": [f.name for f in defs if f.group != "proprietary"],
    }


PROPRIETARY = {"intraday": {"spdi": "spdi", "maai": "maai"}, "daily": {"spdi": "d_spdi", "maai": "d_maai"}}


def _cols(names: list[str], use: list[str]) -> list[int]:
    return [names.index(n) for n in use]


# ---- AITJ の構成要素スコア ----
class ComponentScorer:
    """構成要素（T/S/I/M）ごとに、その要素に属する特徴量だけでロジスティック回帰を学習し、
    スコア = 100 × (2p − 1)（−100〜+100）とする。R/F/N はデータがないため常に None（未取得）。"""

    def __init__(self, scope: str):
        defs = fs.INTRADAY_FEATURES if scope == "intraday" else fs.DAILY_FEATURES
        names = fs.names_for(scope)
        self.groups = {c: _cols(names, [f.name for f in defs if f.component == c]) for c in ("T", "S", "I", "M")}
        self.models: dict[str, object] = {}

    def fit(self, X: np.ndarray, y: np.ndarray) -> ComponentScorer:
        for c, cols in self.groups.items():
            sub = X[:, cols]
            if cols and np.isfinite(sub).any(axis=0).any():
                self.models[c] = md.make_model("lr", "clf").fit(sub, y)
        return self

    def scores(self, X: np.ndarray) -> dict[str, np.ndarray | None]:
        out: dict[str, np.ndarray | None] = {k: None for k in COMPONENT_LABELS}
        for c, m in self.models.items():
            out[c] = 100 * (2 * md.predict_proba(m, X[:, self.groups[c]]) - 1)
        return out


def aitj_values(comp: dict[str, np.ndarray | None], weights: dict[str, float]) -> np.ndarray:
    keys = [k for k, v in comp.items() if v is not None and weights.get(k, 0) > 0]
    if not keys:
        return np.zeros(0)
    wsum = sum(weights[k] for k in keys)
    return sum(weights[k] * comp[k] for k in keys) / wsum  # type: ignore[operator]


def fit_aitj_weights(comp: dict[str, np.ndarray | None], y: np.ndarray) -> dict[str, float]:
    """構成要素スコアから重みを推定する（非負・合計1）。データのない要素は 0。推定できなければ初期値。"""
    from sklearn.linear_model import LogisticRegression
    keys = [k for k, v in comp.items() if v is not None]
    if not keys or len(np.unique(y)) < 2:
        return dict(INITIAL_WEIGHTS)
    Z = np.column_stack([comp[k] / 100 for k in keys])
    coef = LogisticRegression(alpha=2.0, max_iter=300).fit(Z, y).coef_[0]
    w = np.maximum(coef, 0)
    if w.sum() <= 0:
        return dict(INITIAL_WEIGHTS)
    out = {k: 0.0 for k in INITIAL_WEIGHTS}
    for k, v in zip(keys, w / w.sum()):
        out[k] = float(v)
    return out


# ---- 候補 ----
@dataclass
class Candidate:
    name: str
    kind: str  # lr / rf / lgbm / aitj / naive
    fset: str | None = None  # 特徴量の組み合わせの名前
    cols: list[str] | None = None  # 特徴量（単独指標の検証など）
    aitj_fit: bool = False
    topk: int | None = None  # 学習期間の |IC| 上位 k 個だけを使う


def candidates(scope: str, kinds: list[str]) -> list[Candidate]:
    out = [Candidate(f"{k}_all", k, "all") for k in kinds]
    if "lr" in kinds:
        out.append(Candidate("lr_technical", "lr", "technical"))
        out.append(Candidate("lr_top10", "lr", "all", topk=10))
    if "lgbm" in kinds:
        out.append(Candidate("lgbm_no_proprietary", "lgbm", "no_proprietary"))
    for label, col in PROPRIETARY[scope].items():
        out.append(Candidate(f"{label}_only", "lr", None, [col]))
    out.append(Candidate("aitj_initial", "aitj"))
    out.append(Candidate("aitj_fitted", "aitj", aitj_fit=True))
    out.append(Candidate("naive_momentum", "naive"))
    return out


def _ic_rank(X: np.ndarray, r: np.ndarray, names: list[str]) -> list[tuple[str, float]]:
    out = []
    for j, n in enumerate(names):
        ic = md.spearman(X[:, j], r)
        if ic is not None:
            out.append((n, ic))
    return sorted(out, key=lambda x: -abs(x[1]))


@dataclass
class Fitted:
    cand: Candidate
    cols: list[str]
    model: object | None = None
    scorer: ComponentScorer | None = None
    weights: dict[str, float] | None = None
    base: float = 0.5


def fit_candidate(c: Candidate, ds: dsm.Dataset, mask: np.ndarray, y: np.ndarray, r: np.ndarray) -> Fitted:
    names = ds.names
    if c.kind == "naive":
        return Fitted(c, [])
    if c.kind == "aitj":
        sc = ComponentScorer(ds.scope).fit(ds.X[mask], y[mask])
        w = fit_aitj_weights(sc.scores(ds.X[mask]), y[mask]) if c.aitj_fit else dict(INITIAL_WEIGHTS)
        return Fitted(c, [], scorer=sc, weights=w)
    cols = c.cols or feature_sets(ds.scope)[c.fset or "all"]
    if c.topk:
        ranked = _ic_rank(ds.X[mask][:, _cols(names, cols)], r[mask], cols)
        cols = [n for n, _ in ranked[:c.topk]] or cols
    m = md.make_model(c.kind, "clf").fit(ds.X[mask][:, _cols(names, cols)], y[mask])
    return Fitted(c, cols, model=m)


def predict_candidate(f: Fitted, ds: dsm.Dataset, mask: np.ndarray) -> np.ndarray:
    X = ds.X[mask]
    if f.cand.kind == "naive":
        # 直近の値動きの方向がそのまま続くと見る（日中は ret_3、日次は d_ret5 を自身のボラティリティで割る）
        if ds.scope == "intraday":
            x, s = X[:, ds.names.index("ret_3")], X[:, ds.names.index("hv")] * np.sqrt(3)
        else:
            x, s = X[:, ds.names.index("d_ret5")], X[:, ds.names.index("d_hv20")] * np.sqrt(5)
        with np.errstate(divide="ignore", invalid="ignore"):
            p = 0.5 + 0.25 * np.tanh(x / s)
        return np.where(np.isfinite(p), p, 0.5)
    if f.cand.kind == "aitj":
        v = aitj_values(f.scorer.scores(X), f.weights)  # type: ignore[union-attr]
        return 0.5 + v / 200 if len(v) else np.full(len(X), 0.5)
    return md.predict_proba(f.model, X[:, _cols(ds.names, f.cols)])


# ---- 既存の100点スコアとの比較 ----
def existing_scores(src: MarketDataProvider, ds: dsm.Dataset, idx: np.ndarray, settings: Settings) -> dict:
    """指定した行の時点で既存の分析（100点スコア）を計算する。買いと売りの点数差を方向の判断とする。"""
    p = np.full(len(idx), np.nan)
    cand = np.zeros(len(idx), dtype=bool)
    cache: dict[tuple[str, int], tuple] = {}
    for j, i in enumerate(idx):
        code = str(ds.code[i])
        d = date.fromordinal(int(ds.day[i]))
        t = datetime.fromtimestamp(float(ds.t[i]), JST) + timedelta(minutes=5)  # 5分足が確定した時点
        info = src.stock(code)
        if info is None:
            continue
        try:
            key = (code, int(ds.day[i]))
            if key not in cache:
                prior = []
                pd = d
                for _ in range(PRIOR_DAYS):
                    pd = previous_trading_day(pd)
                    prior += src.intraday(code, pd, datetime.combine(pd, datetime.max.time(), JST))
                cache[key] = (prior, src.daily(code, previous_trading_day(d), 80))
            prior, daily = cache[key]
            today = [b for b in src.intraday(code, d, t) if b.t < t]
            f = compute_features(info, today, prior, daily, None, None)
        except (ProviderError, ValueError, KeyError):
            continue
        if f is None:
            continue
        a = analyze(f, settings, "cautious")
        buy = a.best if a.best.direction == "buy" else a.other
        sell = a.other if buy is a.best else a.best
        p[j] = 0.5 + (buy.score - sell.score) / 200
        cand[j] = a.best.label != "様子見"
    return {"p": p, "candidate": cand}


def _metrics_block(r: np.ndarray, p: np.ndarray, t: np.ndarray, short: np.ndarray, prm: ResearchParams) -> dict:
    m = md.classification_metrics(r, p)
    sim = md.trade_sim(r, p, t, short, prm.threshold, prm.cost_bps)
    sim_lat = md.trade_sim(r, p, t, short, prm.threshold, prm.cost_bps + prm.latency_bps)
    return {**{k: (md.fmt(v) if isinstance(v, float) else v) for k, v in m.items()},
            "trade": {k: md.fmt(v) if isinstance(v, float) else v for k, v in asdict(sim).items()},
            "trade_with_latency": {k: md.fmt(v) if isinstance(v, float) else v for k, v in asdict(sim_lat).items()}}


def _group_metrics(keys: np.ndarray, r: np.ndarray, p: np.ndarray, min_n: int = 30) -> list[dict]:
    out = []
    for k in sorted(set(keys.tolist())):
        m = keys == k
        if m.sum() < min_n:
            continue
        y = (r[m] > 0).astype(int)
        out.append({"key": str(k) or "（業種未取得）", "n": int(m.sum()), "auc": md.fmt(md.auc(y, p[m])),
                    "hit": md.fmt(float(((p[m] >= 0.5) == (y == 1)).mean())), "base_up": md.fmt(float(y.mean()))})
    return out


def _range_quantiles(z: np.ndarray) -> dict[str, float] | None:
    z = z[np.isfinite(z)]
    if len(z) < 50:
        return None
    q = np.quantile(z, [0.025, 0.16, 0.5, 0.84, 0.975])
    return {"q025": float(q[0]), "q16": float(q[1]), "q50": float(q[2]), "q84": float(q[3]), "q975": float(q[4])}


# ---- 1つの予測期間の研究 ----
def research_horizon(h: str, ds: dsm.Dataset, prm: ResearchParams, src: MarketDataProvider,
                     settings: Settings) -> dict:
    r_all = ds.targets[h]
    valid = np.isfinite(r_all)
    sub = ds.subset(valid)
    r = sub.targets[h]
    y = (r > 0).astype(int)
    scope = ds.scope
    embargo = 0 if scope == "intraday" else dsm.DAILY_HORIZONS[h]
    min_train = 15 if scope == "intraday" else 100
    splits, dev, hold = md.walk_forward(sub.day, prm.n_folds, prm.holdout_frac, embargo, min_train)
    out: dict = {"horizon": h, "label": dsm.HORIZON_LABELS[h], "group": dsm.HORIZON_GROUP[h], "scope": scope}
    if not splits or dev is None or hold is None:
        out["error"] = "データ不足のため検証できません（期間が短すぎます）"
        return out
    dev_mask = md.in_range(sub.day, dev)
    hold_mask = md.in_range(sub.day, hold)
    out["periods"] = {"dev": [date.fromordinal(dev[0]).isoformat(), date.fromordinal(dev[1]).isoformat()],
                      "holdout": [date.fromordinal(hold[0]).isoformat(), date.fromordinal(hold[1]).isoformat()],
                      "folds": [{"train": [date.fromordinal(s.train_days[0]).isoformat(),
                                           date.fromordinal(s.train_days[1]).isoformat()],
                                 "test": [date.fromordinal(s.test_days[0]).isoformat(),
                                          date.fromordinal(s.test_days[1]).isoformat()]} for s in splits]}
    out["n"] = {"dev": int(dev_mask.sum()), "holdout": int(hold_mask.sum())}

    # 1) 指標の測定（開発期間のみ）：単独の順位相関（IC）と、前半・後半での符号の安定性
    Xd, rd = sub.X[dev_mask], r[dev_mask]
    half = np.median(sub.day[dev_mask])
    first, second = sub.day[dev_mask] <= half, sub.day[dev_mask] > half
    uni = []
    for j, n in enumerate(sub.names):
        ic = md.spearman(Xd[:, j], rd)
        if ic is None:
            continue
        a, b = md.spearman(Xd[first, j], rd[first]), md.spearman(Xd[second, j], rd[second])
        uni.append({"feature": n, "ic": md.fmt(ic), "ic_first": md.fmt(a), "ic_second": md.fmt(b),
                    "stable": bool(a is not None and b is not None and np.sign(a) == np.sign(b)),
                    "component": fs.FEATURES_BY_NAME[n].component})
    uni.sort(key=lambda x: -abs(x["ic"] or 0))
    out["univariate"] = uni

    # 2) 相関の高い特徴量の組（|ρ| ≥ 0.9）：重複の確認
    Xf = np.where(np.isfinite(Xd), Xd, np.nanmedian(np.where(np.isfinite(Xd), Xd, np.nan), axis=0))
    Xf = np.nan_to_num(Xf)
    sd = Xf.std(axis=0)
    ok = sd > 0
    C = np.corrcoef(Xf[:, ok].T) if ok.sum() > 1 else np.zeros((0, 0))
    okn = [n for n, k in zip(sub.names, ok) if k]
    pairs = []
    for i in range(len(okn)):
        for j in range(i + 1, len(okn)):
            if abs(C[i, j]) >= 0.9:
                pairs.append({"a": okn[i], "b": okn[j], "rho": md.fmt(C[i, j], 3)})
    out["redundant_pairs"] = pairs

    # 3) 候補ごとのウォークフォワード検証（開発期間）
    cands = candidates(scope, prm.models)
    dev_results = []
    for c in cands:
        oos_p, oos_r, fold_auc = [], [], []
        for s in splits:
            tr = md.in_range(sub.day, s.train_days)
            te = md.in_range(sub.day, s.test_days)
            if tr.sum() < 50 or te.sum() < 10 or len(np.unique(y[tr])) < 2:
                continue
            f = fit_candidate(c, sub, tr, y, r)
            p = predict_candidate(f, sub, te)
            oos_p.append(p)
            oos_r.append(r[te])
            fold_auc.append(md.auc((r[te] > 0).astype(int), p))
        if not oos_p:
            continue
        P, R = np.concatenate(oos_p), np.concatenate(oos_r)
        m = md.classification_metrics(R, P)
        dev_results.append({"name": c.name, "kind": c.kind, "label": md.MODEL_LABELS.get(c.kind, c.kind),
                            "auc": md.fmt(m["auc"]), "hit": md.fmt(m["hit"]), "logloss": md.fmt(m["logloss"]),
                            "brier": md.fmt(m["brier"]), "fold_auc": [md.fmt(a) for a in fold_auc], "_c": c})
    out["candidates"] = [{k: v for k, v in d.items() if k != "_c"} for d in dev_results]

    # 4) 判定：基準（lr_all）より開発期間の logloss が良く、評価期間の 2/3 以上で AUC が上回る候補だけを採用候補にする
    base = next((d for d in dev_results if d["name"] == "lr_all"), None)
    chosen = base
    reason = "基準モデル（ロジスティック回帰）を上回る候補がありませんでした"
    if base:
        ml = [d for d in dev_results if d["kind"] in ("lr", "rf", "lgbm") and d["name"] != "lr_all"]
        for d in sorted(ml, key=lambda d: d["logloss"] or 9):
            wins = sum(1 for a, b in zip(d["fold_auc"], base["fold_auc"]) if a is not None and b is not None and a > b)
            if (d["logloss"] or 9) < (base["logloss"] or 9) - 0.0005 and wins >= max(1, int(np.ceil(len(base["fold_auc"]) * 2 / 3))):
                chosen = d
                reason = (f"{d['name']} が開発期間で基準より logloss が {base['logloss'] - d['logloss']:.4f} 良く、"
                          f"{wins}/{len(base['fold_auc'])} 回の評価期間で AUC が上回りました")
                break
    if chosen is None:
        out["error"] = "検証できる候補がありませんでした"
        return out

    # 5) 最終評価期間で一度だけ評価（開発期間全体で学習し直す）
    hold_eval = {}
    fitted = {}
    keep = {"lr_all", chosen["name"], "naive_momentum", "aitj_initial", "aitj_fitted", "spdi_only", "maai_only",
            "rf_all", "lgbm_all"}
    for d in dev_results:
        if d["name"] not in keep:
            continue
        f = fit_candidate(d["_c"], sub, dev_mask, y, r)
        fitted[d["name"]] = f
        p = predict_candidate(f, sub, hold_mask)
        hold_eval[d["name"]] = _metrics_block(r[hold_mask], p, sub.t[hold_mask], sub.shortable[hold_mask], prm)
    out["holdout"] = hold_eval
    ch = chosen["name"]
    p_ch = predict_candidate(fitted[ch], sub, hold_mask)
    # 多数の候補から選んだことによる偶然の当たりを避けるため、候補の数で割った水準（Bonferroni）で判定する
    n_tested = max(1, sum(1 for d in dev_results if d["kind"] in ("lr", "rf", "lgbm")))
    ci = md.auc_ci(r[hold_mask], p_ch, sub.day[hold_mask], tail=0.025 / n_tested)
    ci_base = md.auc_ci(r[hold_mask], predict_candidate(fitted["lr_all"], sub, hold_mask), sub.day[hold_mask],
                        tail=0.025 / n_tested)
    out["auc_ci"] = {name: None if c is None else [md.fmt(c[0]), md.fmt(c[1])]
                     for name, c in ((ch, ci), ("lr_all", ci_base))}
    out["adoption_rule"] = (f"最終評価期間の AUC が基準以上で、かつ AUC の信頼区間（下側 {0.025 / n_tested:.4f} 分位、"
                            f"候補 {n_tested} 個で補正）の下限が 0.5 を超えること")
    # 採用の条件：最終評価期間でも基準以上、かつ補正した信頼区間の下限が 0.5 を超える（偶然の範囲ではない）
    confirmed = ((hold_eval[ch]["auc"] or 0) >= (hold_eval["lr_all"]["auc"] or 0)
                 and ci is not None and ci[0] > 0.5)
    adopt = ch != "lr_all" and confirmed
    out["selection"] = {"chosen": ch, "reason": reason, "holdout_confirmed": bool(confirmed),
                        "proposed": ch if adopt else "lr_all",
                        "note": ("最終評価期間でも基準以上だったため、採用候補として提案します" if adopt else
                                 "採用候補なし（基準モデルのまま）" if ch == "lr_all" else
                                 "開発期間では良かったものの、最終評価期間で基準を上回らなかった（または偶然の範囲と区別できなかった）ため提案しません")}

    # 6) 局面・業種・銘柄別の成績（提案するモデル）
    prop = out["selection"]["proposed"]
    p_prop = predict_candidate(fitted[prop], sub, hold_mask)
    rh = r[hold_mask]
    out["by_regime"] = {"trend": _group_metrics(sub.regime_trend[hold_mask], rh, p_prop),
                        "volatility": _group_metrics(sub.regime_vol[hold_mask], rh, p_prop)}
    out["by_sector"] = _group_metrics(sub.sector[hold_mask], rh, p_prop)
    stocks = _group_metrics(sub.code[hold_mask], rh, p_prop, 20)
    stocks.sort(key=lambda x: x["auc"] or 0)
    out["by_stock"] = {"worst": stocks[:5], "best": stocks[-5:][::-1]}
    base_up = float((rh > 0).mean()) if len(rh) else 0.5
    out["error_regimes"] = [g for g in out["by_regime"]["trend"] + out["by_regime"]["volatility"]
                            if g["auc"] is not None and g["auc"] < 0.5]

    # 7) 予測収益率（回帰）と予想範囲の較正：開発期間のウォークフォワードの残差から幅を決め、最終評価期間で確かめる
    pf = fitted[prop]
    kind = pf.cand.kind if pf.cand.kind in md.MODEL_KINDS else "lr"
    cols = pf.cols or feature_sets(scope)["all"]
    zs = []
    for s in splits:
        tr, te = md.in_range(sub.day, s.train_days), md.in_range(sub.day, s.test_days)
        if tr.sum() < 50 or te.sum() < 10:
            continue
        reg = md.make_model(kind, "reg").fit(sub.X[tr][:, _cols(sub.names, cols)], r[tr])
        rhat = reg.predict(sub.X[te][:, _cols(sub.names, cols)])
        scale = sub.sigma[te] * np.sqrt(sub.steps[h][te])
        with np.errstate(divide="ignore", invalid="ignore"):
            zs.append((r[te] - rhat) / scale)
    q = _range_quantiles(np.concatenate(zs)) if zs else None
    reg = md.make_model(kind, "reg").fit(sub.X[dev_mask][:, _cols(sub.names, cols)], r[dev_mask])
    rhat_h = reg.predict(sub.X[hold_mask][:, _cols(sub.names, cols)])
    out["regression"] = {k: md.fmt(v) for k, v in md.regression_metrics(rh, rhat_h).items()}
    if q:
        sc = sub.sigma[hold_mask] * np.sqrt(sub.steps[h][hold_mask])
        lo68, hi68 = rhat_h + q["q16"] * sc, rhat_h + q["q84"] * sc
        lo95, hi95 = rhat_h + q["q025"] * sc, rhat_h + q["q975"] * sc
        fin = np.isfinite(sc)
        out["range"] = {"quantiles": {k: md.fmt(v, 3) for k, v in q.items()},
                        "coverage68": md.fmt(float(((rh >= lo68) & (rh <= hi68))[fin].mean())),
                        "coverage95": md.fmt(float(((rh >= lo95) & (rh <= hi95))[fin].mean()))}

    # 8) 重要度（開発期間全体で学習したもの）と、LightGBM の寄与（SHAP 相当）の平均絶対値
    if pf.model is not None:
        imp = md.feature_importance(pf.model, pf.cols)
        out["importance"] = sorted(({"feature": k, "value": md.fmt(v)} for k, v in imp.items()),
                                   key=lambda x: -(x["value"] or 0))[:15]
    if "lgbm_all" in fitted and fitted["lgbm_all"].model is not None:
        lg = fitted["lgbm_all"]
        Xh = sub.X[hold_mask][:, _cols(sub.names, lg.cols)][:2000]
        contrib = lg.model.predict(Xh, pred_contrib=True)[:, :-1]
        mean_abs = np.abs(contrib).mean(axis=0)
        out["shap_like"] = sorted(({"feature": n, "value": md.fmt(float(v))} for n, v in zip(lg.cols, mean_abs)),
                                  key=lambda x: -(x["value"] or 0))[:15]
    if "aitj_fitted" in fitted:
        out["aitj_weights_fitted"] = {k: md.fmt(v, 3) for k, v in (fitted["aitj_fitted"].weights or {}).items()}

    # 9) 既存の100点スコアとの比較（日中の予測期間のみ。同じ時点で比べる）
    if scope == "intraday" and prm.existing_samples > 0:
        hidx = np.where(hold_mask)[0]
        rng = np.random.default_rng(0)
        pick = np.sort(rng.choice(hidx, size=min(prm.existing_samples, len(hidx)), replace=False))
        ex = existing_scores(src, sub, pick, settings)
        okx = np.isfinite(ex["p"])
        if okx.sum() >= 30:
            rr = r[pick][okx]
            yy = (rr > 0).astype(int)
            pe = ex["p"][okx]
            pos_in_hold = np.searchsorted(hidx, pick[okx])
            pn = p_prop[pos_in_hold]
            cm = ex["candidate"][okx]
            out["existing_comparison"] = {
                "n": int(okx.sum()),
                "existing": {"auc": md.fmt(md.auc(yy, pe)), "hit": md.fmt(float(((pe >= 0.5) == (yy == 1)).mean()))},
                "new": {"auc": md.fmt(md.auc(yy, pn)), "hit": md.fmt(float(((pn >= 0.5) == (yy == 1)).mean()))},
                "existing_candidates_only": {"n": int(cm.sum()),
                                             "hit": md.fmt(float(((pe[cm] >= 0.5) == (yy[cm] == 1)).mean()))
                                             if cm.sum() else None},
                "note": "既存は「買いの点数 − 売りの点数」を方向の判断とみなした比較です（既存のロジックは変更していません）",
            }
    out["base_up_holdout"] = md.fmt(base_up)
    return out


def default_end() -> date:
    from app.data.market import now_jst
    return previous_trading_day(now_jst().date())


def run_research(src: MarketDataProvider, prm: ResearchParams, settings: Settings,
                 progress=None) -> dict:
    t0 = _time.time()
    end = prm.end or default_end()
    codes = prm.codes or [s.code for s in src.universe()]
    hs = [h for h in prm.horizons if h in dsm.HORIZONS]
    report: dict = {"generated_at": datetime.now(JST).isoformat(), "provider": src.name,
                    "provider_label": src.label, "data_kind": "sample" if src.is_sample else "real",
                    "params": {**asdict(prm), "end": end.isoformat()}, "disclaimers": list(DISCLAIMERS),
                    "horizons": {}}
    if src.is_sample:
        report["disclaimers"].insert(0, SAMPLE_DISCLAIMER)
    ds_i = ds_d = None
    if any(dsm.scope_of(h) == "intraday" for h in hs):
        if not src.capabilities.history_intraday:
            report["intraday_error"] = "過去の分足を取得できる提供元がないため、日中の予測は検証できません"
        else:
            days = trading_days_back(end, prm.intraday_days)
            ds_i = dsm.build_intraday(src, codes, days, prm.step)
            report["dataset_intraday"] = {"rows": len(ds_i), "days": len(days), "codes": len(codes),
                                          "from": days[0].isoformat(), "to": days[-1].isoformat()}
    if any(dsm.scope_of(h) == "daily" for h in hs):
        start = trading_days_back(end, prm.daily_days)[0]
        ds_d = dsm.build_daily(src, codes, start, end)
        report["dataset_daily"] = {"rows": len(ds_d), "codes": len(codes), "from": start.isoformat(),
                                   "to": end.isoformat()}
    for h in hs:
        ds = ds_i if dsm.scope_of(h) == "intraday" else ds_d
        if progress:
            progress(f"{dsm.HORIZON_LABELS[h]} を検証中")
        if ds is None or len(ds) == 0:
            report["horizons"][h] = {"horizon": h, "label": dsm.HORIZON_LABELS[h], "error": "データがありません"}
            continue
        try:
            report["horizons"][h] = research_horizon(h, ds, prm, src, settings)
        except Exception as e:  # 1つの予測期間の失敗で全体を止めない（報告に残す）
            log.exception("研究の検証に失敗: %s", h)
            report["horizons"][h] = {"horizon": h, "label": dsm.HORIZON_LABELS[h], "error": f"検証に失敗しました：{e}"}
    report["summary"] = summarize(report)
    report["elapsed_sec"] = round(_time.time() - t0, 1)
    return report


def summarize(report: dict) -> list[dict]:
    """予測期間 × 候補の、最終評価期間の成績の一覧（数値で比較するための表）。"""
    rows = []
    for h, res in report["horizons"].items():
        for name, m in (res.get("holdout") or {}).items():
            rows.append({"horizon": h, "label": res["label"], "candidate": name, "auc": m.get("auc"),
                         "hit": m.get("hit"), "logloss": m.get("logloss"), "brier": m.get("brier"),
                         "ece": m.get("ece"), "base_up": m.get("base_up"),
                         "expectancy": m["trade"]["expectancy"], "pf": m["trade"]["profit_factor"],
                         "trades": m["trade"]["trades"],
                         "proposed": res.get("selection", {}).get("proposed") == name})
    return rows


def proposal_from(report: dict) -> dict:
    """承認されたときに画面の予測で使う設定（予測期間ごとのモデル・特徴量・AITJ の重み）。"""
    out = {}
    for h, res in report["horizons"].items():
        sel = res.get("selection")
        if not sel:
            continue
        name = sel["proposed"]
        hold = res.get("holdout") or {}
        fit_auc = (hold.get("aitj_fitted") or {}).get("auc") or 0
        init_auc = (hold.get("aitj_initial") or {}).get("auc") or 0
        # 推定した AITJ の重みは、最終評価期間で初期値の重み以上だったときだけ提案する
        w = res.get("aitj_weights_fitted") if fit_auc > init_auc else None
        out[h] = {"candidate": name, "aitj_weights": w}
    return out
