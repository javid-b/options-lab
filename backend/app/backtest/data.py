"""Historical inputs for backtests.

Option prices are RECONSTRUCTED: free data sources do not provide historical
option quotes, so each option is valued with the pricing engine from
  * the historical underlying close,
  * an implied-volatility PROXY (one of the methods below), plus a put skew,
  * a risk-free rate (constant or a historical yield series),
  * a constant continuous dividend yield.
Every series value at day t uses only data dated <= t (no look-ahead).

IV proxy methods
  realized  rolling close-to-close volatility over `window` days x `multiplier`
            (multiplier > 1 approximates the usual implied-over-realised premium)
  index     a volatility index close / 100 x multiplier (e.g. ^VIX for SPY, ^VXN for QQQ)
  constant  a fixed level
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from ..marketdata.providers.simulated import surface_iv  # noqa: F401  (re-exported for the engine)

IV_FLOOR, IV_CAP = 0.05, 3.0


@dataclass
class Series:
    dates: list[date]
    close: np.ndarray
    iv: np.ndarray           # ATM implied-vol proxy (NaN during warm-up)
    rate: np.ndarray
    sources: dict = field(default_factory=dict)

    def index_on_or_before(self, d: date) -> int:
        lo, hi = 0, len(self.dates) - 1
        if d < self.dates[0]:
            return -1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.dates[mid] <= d:
                lo = mid
            else:
                hi = mid - 1
        return lo


def _align(dates: list[date], bars: list[dict]) -> np.ndarray:
    """Last known close on or before each date (forward fill); NaN before the first value."""
    pts = sorted((date.fromisoformat(b["date"]) if isinstance(b["date"], str) else b["date"], b["close"])
                 for b in bars if b.get("close") is not None)
    out = np.full(len(dates), np.nan)
    k, last = 0, np.nan
    for i, d in enumerate(dates):
        while k < len(pts) and pts[k][0] <= d:
            last = pts[k][1]
            k += 1
        out[i] = last
    return out


def realized_vol(close: np.ndarray, window: int) -> np.ndarray:
    """Annualised std of daily log returns over the trailing `window` returns (ddof=1)."""
    lr = np.diff(np.log(close))
    out = np.full(len(close), np.nan)
    for i in range(window, len(close)):
        out[i] = lr[i - window:i].std(ddof=1) * math.sqrt(252)
    return out


def build_series(bars: list[dict], iv_cfg: dict, rate_cfg: dict, iv_index_bars: list[dict] | None = None,
                 rate_bars: list[dict] | None = None) -> Series:
    rows = sorted(((date.fromisoformat(b["date"]) if isinstance(b["date"], str) else b["date"], b["close"])
                   for b in bars if b.get("close")), key=lambda x: x[0])
    if len(rows) < 30:
        raise ValueError("not enough price history for a backtest (need at least 30 daily closes)")
    dates = [r[0] for r in rows]
    close = np.array([r[1] for r in rows], float)
    method = iv_cfg.get("method", "realized")
    mult = float(iv_cfg.get("multiplier", 1.1))
    if method == "realized":
        iv = realized_vol(close, int(iv_cfg.get("window", 20))) * mult
        src = f"realised vol {int(iv_cfg.get('window', 20))}d x {mult}"
    elif method == "index":
        if not iv_index_bars:
            raise ValueError(f"no data for volatility index {iv_cfg.get('index_symbol')}")
        iv = _align(dates, iv_index_bars) / 100.0 * mult
        src = f"{iv_cfg.get('index_symbol')} / 100 x {mult}"
    elif method == "constant":
        iv = np.full(len(dates), float(iv_cfg.get("constant", 0.2)))
        src = f"constant {float(iv_cfg.get('constant', 0.2)):.1%}"
    else:
        raise ValueError(f"unknown IV method {method}")
    iv = np.where(np.isfinite(iv), np.clip(iv, IV_FLOOR, IV_CAP), np.nan)
    if rate_cfg.get("method") == "series":
        if not rate_bars:
            raise ValueError(f"no data for rate series {rate_cfg.get('symbol')}")
        rate = _align(dates, rate_bars) / 100.0
        fallback = float(rate_cfg.get("value", 0.04))
        rate = np.where(np.isfinite(rate), rate, fallback)
        rsrc = f"{rate_cfg.get('symbol')} / 100"
    else:
        rate = np.full(len(dates), float(rate_cfg.get("value", 0.04)))
        rsrc = f"constant {float(rate_cfg.get('value', 0.04)):.2%}"
    return Series(dates, close, iv, rate, {"iv": src, "rate": rsrc})


def iv_rank(iv: np.ndarray, i: int, lookback: int) -> float | None:
    """Percentile of iv[i] within the trailing `lookback` values (inclusive), using data <= i."""
    lo = max(0, i - lookback + 1)
    w = iv[lo:i + 1]
    w = w[np.isfinite(w)]
    if len(w) < max(10, lookback // 5) or not np.isfinite(iv[i]):
        return None
    mn, mx = w.min(), w.max()
    return float((iv[i] - mn) / (mx - mn)) if mx > mn else 0.5


def sma(close: np.ndarray, i: int, n: int) -> float | None:
    if i + 1 < n:
        return None
    return float(close[i - n + 1:i + 1].mean())


def regime_labels(close: np.ndarray, lookback: int = 63, band: float = 0.05) -> list[str]:
    """Bull / bear / sideways from the trailing `lookback`-day underlying return (data <= t)."""
    out = []
    for i in range(len(close)):
        j = max(0, i - lookback)
        ret = close[i] / close[j] - 1 if i > 0 else 0.0
        out.append("bull" if ret > band else ("bear" if ret < -band else "sideways"))
    return out
