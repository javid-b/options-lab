"""Implied volatility solvers.

The IV is the volatility that makes the model price equal to an observed
market price. For American options the BAW model is used by default so that
early-exercise premium is not mis-attributed to volatility.

Returns ``None`` when no volatility in [IV_MIN, IV_MAX] reproduces the price
(e.g. price below intrinsic / no-arbitrage bound, or zero bid).
"""
from __future__ import annotations

import math

from scipy.optimize import brentq

from . import engine

IV_MIN = 0.005
IV_MAX = 5.0


def implied_vol(price: float, S: float, K: float, T: float, r: float, q: float,
                is_call: bool, model: str = "baw") -> float | None:
    if price is None or not math.isfinite(price) or price <= 0 or T <= 0 or S <= 0 or K <= 0:
        return None

    def f(sig):
        return float(engine.price(model, S, K, T, r, q, sig, is_call)) - price

    lo, hi = f(IV_MIN), f(IV_MAX)
    if lo >= -1e-9:
        # Price is at/below the zero-vol bound (deep ITM with tiny time value)
        return None
    if hi < 0:
        return None
    try:
        return float(brentq(f, IV_MIN, IV_MAX, xtol=1e-7, maxiter=200))
    except ValueError:
        return None
