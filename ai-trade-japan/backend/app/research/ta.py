"""研究用の時系列計算（すべて「その位置までのデータだけ」で計算する。計算できない位置は NaN）。

既存の app/core/indicators.py にある SMA/EMA/RSI/MACD/ATR/VWAP はそちらを使い、ここでは重複して作らない。
"""
from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from app.core import indicators as ind


def _win(x: np.ndarray, n: int) -> np.ndarray | None:
    return sliding_window_view(x, n) if len(x) >= n else None


def roll_mean(x: np.ndarray, n: int) -> np.ndarray:
    return ind.sma(x, n)


def roll_std(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    w = _win(x, n)
    if w is not None:
        out[n - 1:] = w.std(axis=1)
    return out


def roll_max(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    w = _win(x, n)
    if w is not None:
        out[n - 1:] = w.max(axis=1)
    return out


def roll_min(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    w = _win(x, n)
    if w is not None:
        out[n - 1:] = w.min(axis=1)
    return out


def shift(x: np.ndarray, k: int = 1) -> np.ndarray:
    """k 個前の値（先頭は NaN）。"""
    out = np.full(len(x), np.nan)
    if k < len(x):
        out[k:] = x[:-k] if k > 0 else x
    return out


def log_ret(c: np.ndarray, k: int = 1) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.log(c / shift(c, k))


def past_z(x: np.ndarray, n: int) -> np.ndarray:
    """(x_t − 直前 n 個の平均) / 直前 n 個の標準偏差。x_t 自身は平均・標準偏差に含めない。

    窓の中の欠損は除いて計算する（有効な値が n/2 未満なら NaN）。
    """
    z = np.full(len(x), np.nan)
    w = _win(x, n)
    if w is None:
        return z
    valid = (~np.isnan(w)).sum(axis=1)
    filled = np.where(np.isnan(w), 0.0, w)
    with np.errstate(divide="ignore", invalid="ignore"):
        mu = filled.sum(axis=1) / valid
        var = (np.where(np.isnan(w), 0.0, (w - mu[:, None]) ** 2)).sum(axis=1) / valid
        sd = np.sqrt(var)
        mu = np.where(valid >= max(2, n // 2), mu, np.nan)
        # 窓 [i−n+1, i] の統計を i+1 番目の値に使う
        z[n:] = (x[n:] - mu[:-1]) / sd[:-1]
    z[~np.isfinite(z)] = np.nan
    return z


def stoch_k(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int = 14) -> np.ndarray:
    hh, ll = roll_max(h, n), roll_min(l, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        k = 100 * (c - ll) / (hh - ll)
    k[~np.isfinite(k)] = np.nan
    return k


def cci(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int = 20) -> np.ndarray:
    tp = (h + l + c) / 3
    out = np.full(len(c), np.nan)
    w = _win(tp, n)
    if w is not None:
        m = w.mean(axis=1)
        md = np.abs(w - m[:, None]).mean(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            out[n - 1:] = (tp[n - 1:] - m) / (0.015 * md)
    out[~np.isfinite(out)] = np.nan
    return out


def adx(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int = 14) -> np.ndarray:
    """Wilder の ADX。"""
    out = np.full(len(c), np.nan)
    if len(c) < 2 * n + 1:
        return out
    up = np.diff(h)
    dn = -np.diff(l)
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    prev = c[:-1]
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - prev), np.abs(l[1:] - prev)))

    def wilder(x: np.ndarray) -> np.ndarray:
        s = np.full(len(x), np.nan)
        s[n - 1] = x[:n].sum()
        for i in range(n, len(x)):
            s[i] = s[i - 1] - s[i - 1] / n + x[i]
        return s
    atr_s, p_s, m_s = wilder(tr), wilder(pdm), wilder(mdm)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi = 100 * p_s / atr_s
        mdi = 100 * m_s / atr_s
        dx = 100 * np.abs(pdi - mdi) / (pdi + mdi)
    dx[~np.isfinite(dx)] = 0.0
    a = np.full(len(dx), np.nan)
    start = 2 * n - 2
    if start < len(dx):
        a[start] = np.nanmean(dx[n - 1:start + 1])
        for i in range(start + 1, len(dx)):
            a[i] = (a[i - 1] * (n - 1) + dx[i]) / n
    out[1:] = a
    return out


def roll_corr_beta(y: np.ndarray, x: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """y（銘柄の収益率）と x（指数の収益率）の直近 n 個の相関とベータ。"""
    corr = np.full(len(y), np.nan)
    beta = np.full(len(y), np.nan)
    if len(y) < n:
        return corr, beta
    wy, wx = sliding_window_view(y, n), sliding_window_view(x, n)
    ok = ~(np.isnan(wy).any(axis=1) | np.isnan(wx).any(axis=1))
    my, mx = wy.mean(axis=1, keepdims=True), wx.mean(axis=1, keepdims=True)
    cov = ((wy - my) * (wx - mx)).mean(axis=1)
    vx = wx.var(axis=1)
    vy = wy.var(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        c = cov / np.sqrt(vx * vy)
        b = cov / vx
    c[~ok | ~np.isfinite(c)] = np.nan
    b[~ok | ~np.isfinite(b)] = np.nan
    corr[n - 1:], beta[n - 1:] = c, b
    return corr, beta


def higher_highs(h: np.ndarray, l: np.ndarray, n: int = 6) -> np.ndarray:
    """直近 n 本のうち「高値と安値がともに前の足より高い」本数 − 「ともに低い」本数（−n〜+n）。"""
    hh = (h > shift(h)) & (l > shift(l))
    ll = (h < shift(h)) & (l < shift(l))
    s = hh.astype(float) - ll.astype(float)
    s[0] = np.nan
    return ind.sma(np.nan_to_num(s), n) * n
