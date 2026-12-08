"""テクニカル指標。入力は古い順の配列。値が計算できない位置は NaN。"""
from __future__ import annotations

import numpy as np

from app.data.providers.base import Bar


def arrays(bars: list[Bar]) -> dict[str, np.ndarray]:
    return {
        "o": np.array([b.o for b in bars], dtype=float),
        "h": np.array([b.h for b in bars], dtype=float),
        "l": np.array([b.l for b in bars], dtype=float),
        "c": np.array([b.c for b in bars], dtype=float),
        "v": np.array([b.v for b in bars], dtype=float),
    }


def sma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        cs = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def ema(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    k = 2 / (n + 1)
    out[n - 1] = x[:n].mean()
    for i in range(n, len(x)):
        out[i] = x[i] * k + out[i - 1] * (1 - k)
    return out


def rsi(c: np.ndarray, n: int = 14) -> np.ndarray:
    """Wilder の RSI。"""
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    d = np.diff(c)
    gain = np.where(d > 0, d, 0.0)
    loss = np.where(d < 0, -d, 0.0)
    ag = gain[:n].mean()
    al = loss[:n].mean()
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(c)):
        ag = (ag * (n - 1) + gain[i - 1]) / n
        al = (al * (n - 1) + loss[i - 1]) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def macd(c: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    line = ema(c, fast) - ema(c, slow)
    sig = np.full(len(c), np.nan)
    valid = ~np.isnan(line)
    if valid.sum() >= signal:
        start = int(np.argmax(valid))
        sig[start:] = ema(line[start:], signal)
    return line, sig, line - sig


def bollinger(c: np.ndarray, n: int = 20, k: float = 2.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    mid = sma(c, n)
    sd = np.full(len(c), np.nan)
    for i in range(n - 1, len(c)):
        sd[i] = c[i - n + 1:i + 1].std()
    return mid + k * sd, mid, mid - k * sd


def bollinger_last(c: np.ndarray, n: int = 20, k: float = 2.0) -> tuple[float | None, float | None]:
    """最後の足のボリンジャーバンド（上限, 下限）だけを計算する。"""
    if len(c) < n:
        return None, None
    w = c[-n:]
    m, sd = float(w.mean()), float(w.std())
    return m + k * sd, m - k * sd


def atr(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int = 14) -> np.ndarray:
    """Wilder の ATR。"""
    out = np.full(len(c), np.nan)
    if len(c) < n + 1:
        return out
    prev = np.concatenate([[c[0]], c[:-1]])
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev), np.abs(l - prev)))
    out[n] = tr[1:n + 1].mean()
    for i in range(n + 1, len(c)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def vwap(h: np.ndarray, l: np.ndarray, c: np.ndarray, v: np.ndarray) -> np.ndarray:
    """当日累積の VWAP（典型価格 × 出来高）。出来高 0 の間は終値。"""
    tp = (h + l + c) / 3
    cv = np.cumsum(v)
    ctpv = np.cumsum(tp * v)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(cv > 0, ctpv / np.where(cv > 0, cv, 1), c)
    return out


def last(x: np.ndarray) -> float | None:
    if len(x) == 0 or np.isnan(x[-1]):
        return None
    return float(x[-1])
