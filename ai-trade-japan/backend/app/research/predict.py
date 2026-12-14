"""分析画面の「AI総合予測（AITJ・6つの予測期間）」。

- 使うモデルは、ユーザーが研究画面で承認した設定。承認がなければ基準モデル（ロジスティック回帰）で、
  画面に「未承認（基準モデル）」と表示する。AI が自分で設定を切り替えることはない。
- 学習は前営業日までのデータだけで行う（当日のデータは使わない）。学習結果は日ごとに作り直す（保存しない）。
- データの状態が予測に使えない・データ信頼度（DFI）が足りない・特徴量が足りないときは予測しない。
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import numpy as np

from app.data.market import (
    JST, is_trading_day, latest_session_date, market_phase, previous_trading_day, trading_days_back,
)
from app.data.providers.base import Bar, MarketDataProvider, ProviderError
from app.research import dataset as dsm
from app.research import featureset as fs
from app.research import modeling as md
from app.research.engine import ComponentScorer, Candidate, Fitted, aitj_values, candidates, fit_candidate, predict_candidate
from app.research.indices import COMPONENT_LABELS, INITIAL_WEIGHTS, aitj, dfi
from app.research.sectors import peers, sector_of

log = logging.getLogger(__name__)

DEFAULT_CANDIDATE = "lr_all"
TRAIN_INTRADAY_DAYS = 40
TRAIN_DAILY_DAYS = 250
FLAT_BAND = 0.05  # 上昇確率が 0.5±この幅なら「方向感なし」
PREDICT_STATES = ("realtime", "delayed", "sample")
DISCLAIMER = ("過去のデータから学習した統計的な予測で、将来の株価を保証するものではありません。"
              "予測の範囲から外れることもあります。売買の判断は既存の分析（100点スコア・売買計画）とご自身の判断で行ってください。"
              "自動で発注することはありません。")


@dataclass
class HModel:
    horizon: str
    candidate: str
    fitted: Fitted
    reg: object
    cols: list[str]
    q: dict[str, float] | None
    mfe_med: float | None
    mae_med: float | None
    cal: dict
    scorer: ComponentScorer
    weights: dict[str, float]
    n_train: int


@dataclass
class Bundle:
    key: str
    trained_at: datetime
    train_end: date
    data_kind: str
    models: dict[str, HModel] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    periods: dict[str, list[str]] = field(default_factory=dict)


def config_key(cfg: dict, train_end: date, provider: str) -> str:
    raw = json.dumps({"cfg": cfg, "end": train_end.isoformat(), "p": provider}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _cand(name: str, scope: str) -> Candidate:
    for c in candidates(scope, md.MODEL_KINDS):
        if c.name == name:
            return c
    return next(c for c in candidates(scope, md.MODEL_KINDS) if c.name == DEFAULT_CANDIDATE)


def _train_horizon(h: str, ds: dsm.Dataset, cfg: dict) -> HModel | str:
    r_all = ds.targets[h]
    sub = ds.subset(np.isfinite(r_all))
    r = sub.targets[h]
    y = (r > 0).astype(int)
    u = np.unique(sub.day)
    min_days = 15 if ds.scope == "intraday" else 80
    if len(u) < min_days or len(np.unique(y)) < 2:
        return "学習データが不足しているため予測しません"
    c = _cand((cfg.get(h) or {}).get("candidate") or DEFAULT_CANDIDATE, ds.scope)
    weights = (cfg.get(h) or {}).get("aitj_weights") or dict(INITIAL_WEIGHTS)
    # 学習期間の最後の 25% を較正用に取り分け、残りで学習 → 較正用で成績と予測範囲の幅を測る → 全体で学習し直す
    cut = u[int(len(u) * 0.75)]
    embargo = 0 if ds.scope == "intraday" else dsm.DAILY_HORIZONS[h]
    tr = sub.day < (u[max(0, int(len(u) * 0.75) - embargo)])
    te = sub.day >= cut
    f = fit_candidate(c, sub, tr, y, r)
    p = predict_candidate(f, sub, te)
    cols = f.cols or fs.names_for(ds.scope)
    ix = [sub.names.index(n) for n in cols]
    kind = c.kind if c.kind in md.MODEL_KINDS else "lr"
    reg = md.make_model(kind, "reg").fit(sub.X[tr][:, ix], r[tr])
    scale = sub.sigma[te] * np.sqrt(sub.steps[h][te])
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (r[te] - reg.predict(sub.X[te][:, ix])) / scale
    z = z[np.isfinite(z)]
    q = None
    if len(z) >= 50:
        qq = np.quantile(z, [0.025, 0.16, 0.5, 0.84, 0.975])
        q = dict(zip(("q025", "q16", "q50", "q84", "q975"), map(float, qq)))
    m = md.classification_metrics(r[te], p)
    cal = {"auc": md.fmt(m["auc"]), "hit": md.fmt(m["hit"]), "n": m["n"], "base_up": md.fmt(m["base_up"]),
           "period": [date.fromordinal(int(cut)).isoformat(), date.fromordinal(int(u[-1])).isoformat()]}
    full = np.ones(len(sub), dtype=bool)
    f_all = fit_candidate(c, sub, full, y, r)
    reg_all = md.make_model(kind, "reg").fit(sub.X[:, ix], r)
    sc = sub.sigma * np.sqrt(sub.steps[h])
    with np.errstate(divide="ignore", invalid="ignore"):
        up = sub.mfe[h] / sc
        dn = sub.mae[h] / sc
    up, dn = up[np.isfinite(up)], dn[np.isfinite(dn)]
    scorer = ComponentScorer(ds.scope).fit(sub.X, y)
    return HModel(h, c.name, f_all, reg_all, cols, q, float(np.median(up)) if len(up) else None,
                  float(np.median(dn)) if len(dn) else None, cal, scorer, weights, int(len(sub)))


def train_bundle(src: MarketDataProvider, cfg: dict, train_end: date, key: str) -> Bundle:
    b = Bundle(key, datetime.now(JST), train_end, "sample" if src.is_sample else "real")
    codes = [s.code for s in src.universe()]
    if src.capabilities.history_intraday:
        days = trading_days_back(train_end, TRAIN_INTRADAY_DAYS)
        ds_i = dsm.build_intraday(src, codes, days, step=3)
        b.periods["intraday"] = [days[0].isoformat(), days[-1].isoformat()]
    else:
        ds_i = None
    start = trading_days_back(train_end, TRAIN_DAILY_DAYS)[0]
    ds_d = dsm.build_daily(src, codes, start, train_end)
    b.periods["daily"] = [start.isoformat(), train_end.isoformat()]
    for h in dsm.HORIZONS:
        ds = ds_i if dsm.scope_of(h) == "intraday" else ds_d
        if ds is None or len(ds) == 0:
            b.errors[h] = ("過去の分足を取得できる提供元がないため、日中の予測はしません" if ds is None
                           else "学習データがないため予測しません")
            continue
        try:
            res = _train_horizon(h, ds, cfg)
        except Exception as e:  # 1つの予測期間の失敗で全体を止めない
            log.exception("予測モデルの学習に失敗: %s", h)
            res = f"学習に失敗しました：{e}"
        if isinstance(res, str):
            b.errors[h] = res
        else:
            b.models[h] = res
    return b


class Predictor:
    """学習済みモデルを日ごとに持つ。学習は別スレッドで行い、終わるまでは「学習中」を返す。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bundles: dict[str, Bundle] = {}
        self._training: set[str] = set()
        self._errors: dict[str, str] = {}

    def get(self, src: MarketDataProvider, cfg: dict, train_end: date, background: bool = True) -> tuple[str, Bundle | None]:
        key = config_key(cfg, train_end, src.name)
        with self._lock:
            if key in self._bundles:
                return "ready", self._bundles[key]
            if key in self._errors:
                return "error", None
            if key in self._training:
                return "training", None
            self._training.add(key)

        def work() -> None:
            try:
                b = train_bundle(src, cfg, train_end, key)
                with self._lock:
                    self._bundles = {k: v for k, v in self._bundles.items() if v.train_end >= train_end}
                    self._bundles[key] = b
            except Exception as e:
                log.exception("予測モデルの学習に失敗")
                with self._lock:
                    self._errors[key] = str(e)
            finally:
                with self._lock:
                    self._training.discard(key)
        if background:
            threading.Thread(target=work, daemon=True).start()
            return "training", None
        work()
        with self._lock:
            return ("ready", self._bundles[key]) if key in self._bundles else ("error", None)

    def error(self, cfg: dict, train_end: date, provider: str) -> str | None:
        return self._errors.get(config_key(cfg, train_end, provider))


# ---- 現在の特徴量 ----
def _intraday(provider: MarketDataProvider, code: str, d: date, now: datetime, index: bool = False) -> list[Bar]:
    try:
        return provider.index_intraday(code, d, now) if index else provider.intraday(code, d, now)
    except (ProviderError, KeyError, ValueError):
        return []


def _daily(provider: MarketDataProvider, code: str, end: date, n: int, index: bool = False) -> list[Bar]:
    try:
        bars = provider.index_daily(code, end, n) if index else provider.daily(code, end, n)
    except (ProviderError, KeyError, ValueError):
        return []
    return [b for b in bars if b.t.date() <= end]


def intraday_row(provider: MarketDataProvider, code: str, now: datetime) -> tuple[np.ndarray, fs.DayBars] | str:
    session = latest_session_date(now)
    prev_d = previous_trading_day(session)
    today = fs.DayBars.from_1m(_intraday(provider, code, session, now), now)
    if today is None or len(today.c) < 3:
        return "当日の5分足が足りません（寄り付き直後など）"
    if not today.complete.all():
        return "当日の5分足に欠けがあるため予測しません（補完はしません）"
    prev = fs.DayBars.from_1m(_intraday(provider, code, prev_d, now))
    daily = _daily(provider, code, prev_d, 120)
    if len(daily) < 30:
        return "日足が足りません"
    tx_daily = _daily(provider, "TOPIX", prev_d, 120, True)
    tx = fs.DayBars.from_1m(_intraday(provider, "TOPIX", session, now, True), now)
    tx_prev = fs.DayBars.from_1m(_intraday(provider, "TOPIX", prev_d, now, True))
    nk = fs.DayBars.from_1m(_intraday(provider, "N225", session, now, True), now)
    universe = [s.code for s in provider.universe()]
    pr = []
    for p in peers(code, universe):
        pb = fs.DayBars.from_1m(_intraday(provider, p, session, now), now)
        if pb:
            pr.append(dict(zip(pb.t, np.log(pb.c / pb.day_open))))
    peer_ro = None
    if pr:
        mat = np.array([[m.get(t, np.nan) for t in today.t] for m in pr])
        cnt = (~np.isnan(mat)).sum(axis=0)
        peer_ro = np.where(cnt > 0, np.nansum(mat, axis=0) / np.maximum(cnt, 1), np.nan)
    to = [x.va if x.va is not None else x.c * x.v for x in daily[-20:]]
    X = fs.intraday_matrix(today, prev, daily, tx, nk, tx_prev, tx_daily, peer_ro, float(np.mean(to)))
    return X[-1], today


def daily_row(provider: MarketDataProvider, code: str, now: datetime) -> tuple[np.ndarray, Bar] | str:
    phase = market_phase(now)
    session = latest_session_date(now)
    base_day = previous_trading_day(session) if phase in ("open", "lunch") else session
    daily = _daily(provider, code, base_day, 200)
    if len(daily) < 81:
        return "日足が足りません"
    if daily[-1].t.date() < base_day:
        # 古い日足を基準にすると、すでに結果の出た日を「予測」してしまうため出さない
        return (f"{base_day:%m/%d} の日足がまだないため予測しません"
                "（日足の更新後に、翌営業日以降の予測を表示します）")
    tx = _daily(provider, "TOPIX", base_day, 200, True)
    nk = _daily(provider, "N225", base_day, 200, True)
    universe = [s.code for s in provider.universe()]
    pr = []
    for p in peers(code, universe):
        pb = _daily(provider, p, base_day, 10)
        if len(pb) > 5:
            pr.append({pb[-1].t.date(): float(np.log(pb[-1].c / pb[-6].c))})
    peer5 = None
    if pr:
        vals = [m.get(daily[-1].t.date()) for m in pr]
        vals = [v for v in vals if v is not None]
        if vals:
            peer5 = np.full(len(daily), np.nan)
            peer5[-1] = float(np.mean(vals))
    X = fs.daily_matrix(daily, tx, nk, peer5)
    return X[-1], daily[-1]


def _target_time(h: str, today: fs.DayBars | None, base_daily: Bar | None) -> tuple[datetime | None, str | None]:
    """予測の対象時刻。前場・後場をまたぐもの・大引けが近いものは作らない（理由を返す）。"""
    if h in dsm.INTRADAY_HORIZONS:
        assert today is not None
        t = today.t[-1]
        if t.time() > dsm.LAST_DECISION:
            return None, "大引けが近いため予測しません"
        k = dsm.INTRADAY_HORIZONS[h]
        if k is None:
            return datetime.combine(t.date(), time(15, 30), JST), None
        target = t + timedelta(minutes=5 * (k + 1))
        if fs.session_half(t) != fs.session_half(target - timedelta(minutes=5)) or \
                (fs.session_half(t) == 0 and target > datetime.combine(t.date(), time(11, 30), JST)):
            return None, "昼休みをまたぐため予測しません"
        if target > datetime.combine(t.date(), time(15, 30), JST):
            return None, "大引けをまたぐため予測しません"
        return target, None
    assert base_daily is not None
    d = base_daily.t.date()
    k = dsm.DAILY_HORIZONS[h]
    n = 0
    while n < k:
        d += timedelta(days=1)
        if is_trading_day(d):
            n += 1
    return datetime.combine(d, time(15, 30), JST), None


def _reasons(m: HModel, x: np.ndarray, names: list[str]) -> dict:
    kind = m.fitted.cand.kind
    if kind not in ("lr", "lgbm") or m.fitted.model is None:
        return {"available": False, "note": "このモデル（ランダムフォレストなど）は1件ごとの寄与を表示できません。"
                                         "AITJ の構成要素スコアをご覧ください"}
    xv = x[[names.index(n) for n in m.fitted.cols]]
    c = md.contributions(m.fitted.model, kind, xv, m.fitted.cols) or {}
    items = sorted(c.items(), key=lambda kv: kv[1])
    fmt = lambda kv: {"feature": kv[0], "label": fs.SHORT_LABELS.get(kv[0], kv[0]),  # noqa: E731
                      "component": fs.FEATURES_BY_NAME[kv[0]].component, "value": md.fmt(kv[1], 4),
                      "x": md.fmt(float(xv[m.fitted.cols.index(kv[0])]), 5)}
    return {"available": True, "method": "LightGBM の寄与（SHAP 相当）" if kind == "lgbm" else "係数 × 標準化した値",
            "plus": [fmt(kv) for kv in items[::-1][:4] if kv[1] > 0],
            "minus": [fmt(kv) for kv in items[:4] if kv[1] < 0],
            "note": "寄与はモデルの計算上の内訳で、値動きの原因（因果）ではありません"}


def _confidence(auc_cal: float | None, p: float) -> tuple[int, str]:
    """予測の確信度（目安）= 100 × 検証成績の強さ × 確率の偏り。検証成績の強さ = clip((AUC − 0.5) / 0.2, 0, 1)。"""
    skill = 0.0 if auc_cal is None else float(np.clip((auc_cal - 0.5) / 0.2, 0, 1))
    v = int(round(100 * skill * abs(2 * p - 1)))
    return v, "高" if v >= 40 else "中" if v >= 15 else "低"


def horizon_prediction(h: str, m: HModel, x: np.ndarray, names: list[str], price: float, sigma: float,
                       base_time: datetime, target: datetime) -> dict:
    xs = x.reshape(1, -1)
    cols = [names.index(n) for n in m.cols]
    # 予測に使う主要な特徴量が欠けていれば予測しない（欠けた値を推測で埋めない。モデル内の補完は学習期間の中央値）
    missing = float(np.isnan(x[cols]).mean())
    if missing > 0.3:
        return {"available": False, "reason": f"特徴量の {missing:.0%} が計算できないため予測しません"}
    sub = dsm.Dataset("x", names, xs, np.zeros(1), np.zeros(1), np.array([""]), np.array([""]),
                      np.zeros(1, dtype=bool), np.zeros(1), np.zeros(1), np.array([""]), np.array([""]))
    p = float(predict_candidate(m.fitted, sub, np.ones(1, dtype=bool))[0])
    rhat = float(m.reg.predict(xs[:, cols])[0])
    steps = dsm.INTRADAY_HORIZONS.get(h) or dsm.DAILY_HORIZONS.get(h)
    if steps is None:  # 当日終値：残りの5分足の本数
        end = datetime.combine(base_time.date(), time(15, 30), JST)
        steps = max(1, int((end - base_time).total_seconds() // 300) - (12 if base_time.time() < time(11, 30) else 0))
    scale = sigma * np.sqrt(steps) if np.isfinite(sigma) and sigma > 0 else None
    rng = None
    if m.q and scale:
        rng = {"lo68": price * np.exp(rhat + m.q["q16"] * scale), "hi68": price * np.exp(rhat + m.q["q84"] * scale),
               "lo95": price * np.exp(rhat + m.q["q025"] * scale), "hi95": price * np.exp(rhat + m.q["q975"] * scale)}
        rng = {k: round(float(v), 2) for k, v in rng.items()}
    conf, conf_label = _confidence(m.cal.get("auc"), p)
    comp = m.scorer.scores(xs)
    comp_scores = {k: (None if v is None else float(v[0])) for k, v in comp.items()}
    a = aitj(comp_scores, m.weights)
    direction = "up" if p >= 0.5 + FLAT_BAND else "down" if p <= 0.5 - FLAT_BAND else "flat"
    return {
        "available": True, "horizon": h, "label": dsm.HORIZON_LABELS[h], "group": dsm.HORIZON_GROUP[h],
        "base_price": price, "base_time": base_time.isoformat(), "target_time": target.isoformat(),
        "pred_logret": round(rhat, 5), "pred_price": round(price * float(np.exp(rhat)), 2),
        "pred_change_pct": round((float(np.exp(rhat)) - 1) * 100, 2),
        "p_up": round(p, 3), "p_down": round(1 - p, 3), "direction": direction, "range": rng,
        "max_up_est": None if m.mfe_med is None or not scale else round(price * float(np.exp(m.mfe_med * scale)), 2),
        "max_down_est": None if m.mae_med is None or not scale else round(price * float(np.exp(m.mae_med * scale)), 2),
        "confidence": conf, "confidence_label": conf_label,
        "model": {"candidate": m.candidate, "label": md.MODEL_LABELS.get(m.fitted.cand.kind, m.fitted.cand.kind),
                  "n_train": m.n_train, "validation": m.cal},
        "aitj": {**a, "value": None if a["value"] is None else round(a["value"], 1),
                 "components": {k: {**v, "score": None if v["score"] is None else round(v["score"], 1)}
                                for k, v in a["components"].items()}},
        "reasons": _reasons(m, x, names),
    }


def build_prediction(provider: MarketDataProvider, bundle: Bundle, code: str, now: datetime, quality,
                     is_sample: bool, approved: dict | None) -> dict:
    """1銘柄の6つの予測期間の予測。"""
    issues = len(quality.issues) if quality else 0
    d = dfi(quality.state if quality else "none", 0.0, issues, None, None, is_sample)
    out: dict = {"dfi": d.to_dict(), "horizons": {}, "disclaimer": DISCLAIMER,
                 "model_status": {"approved": bool(approved), "run_id": (approved or {}).get("run_id"),
                                  "label": "承認済みの設定" if approved else "未承認（基準モデル：ロジスティック回帰）",
                                  "trained_at": bundle.trained_at.isoformat(), "train_end": bundle.train_end.isoformat(),
                                  "periods": bundle.periods, "data_kind": bundle.data_kind}}
    phase = market_phase(now)
    intraday_ok = quality is not None and quality.state in PREDICT_STATES and phase in ("open", "lunch")
    irow = intraday_row(provider, code, now) if intraday_ok else None
    drow = daily_row(provider, code, now)
    if not d.usable:
        reason = f"データ信頼度（DFI {d.value:.0f}）が基準（{d.to_dict()['min']}）未満のため予測しません"
        out["horizons"] = {h: {"available": False, "label": dsm.HORIZON_LABELS[h], "reason": reason} for h in dsm.HORIZONS}
        return out
    for h in dsm.HORIZONS:
        lbl = dsm.HORIZON_LABELS[h]
        if h in bundle.errors:
            out["horizons"][h] = {"available": False, "label": lbl, "reason": bundle.errors[h]}
            continue
        m = bundle.models[h]
        if h in dsm.INTRADAY_HORIZONS:
            if not intraday_ok:
                reason = ("取引時間外のため、日中の予測はしません" if phase not in ("open", "lunch") else
                          "日次更新・日足のデータ（リアルタイムではない）のため、日中の予測はしません")
                out["horizons"][h] = {"available": False, "label": lbl, "reason": reason}
                continue
            if isinstance(irow, str):
                out["horizons"][h] = {"available": False, "label": lbl, "reason": irow}
                continue
            x, today = irow  # type: ignore[misc]
            target, why = _target_time(h, today, None)
            if target is None:
                out["horizons"][h] = {"available": False, "label": lbl, "reason": why}
                continue
            base_time = today.t[-1] + timedelta(minutes=5)
            out["horizons"][h] = horizon_prediction(h, m, x, fs.INTRADAY_NAMES, float(today.c[-1]),
                                                    float(x[fs.INTRADAY_NAMES.index("hv")]), base_time, target)
        else:
            if isinstance(drow, str):
                out["horizons"][h] = {"available": False, "label": lbl, "reason": drow}
                continue
            x, last = drow  # type: ignore[misc]
            target, _ = _target_time(h, None, last)
            base_time = datetime.combine(last.t.date(), time(15, 30), JST)
            out["horizons"][h] = horizon_prediction(h, m, x, fs.DAILY_NAMES, float(last.c),
                                                    float(x[fs.DAILY_NAMES.index("d_hv20")]), base_time, target)
            out["horizons"][h]["note"] = f"{last.t.date():%m/%d} の終値を基準にした予測です"
    return out
