"""Vectorised implied-volatility solver (bisection on whole arrays).

Used for whole option chains, where solving contract-by-contract with an
American model would be too slow. Bisection is monotone-safe because option
value is strictly increasing in volatility wherever IV is identifiable.
Entries with no solution in [lo, hi] (price outside the model's bounds, or no
time value for an American option) are returned as NaN.
"""
from __future__ import annotations

import numpy as np

from . import engine


def implied_vol_vector(prices, S, K, T, r, q, is_call, model: str = "baw",
                       lo: float = 0.005, hi: float = 5.0, iters: int = 48):
    prices, S, K, T, r, q = np.broadcast_arrays(*[np.asarray(x, dtype=float) for x in (prices, S, K, T, r, q)])
    is_call = np.broadcast_to(np.asarray(is_call, dtype=bool), prices.shape)
    out = np.full(prices.shape, np.nan)
    valid = np.isfinite(prices) & (prices > 0) & (T > 0) & (S > 0) & (K > 0)
    if not np.any(valid):
        return out
    p, s, k, t, rr, qq, c = (a[valid] for a in (prices, S, K, T, r, q, is_call))
    f_lo = engine.price(model, s, k, t, rr, qq, np.full_like(p, lo), c) - p
    f_hi = engine.price(model, s, k, t, rr, qq, np.full_like(p, hi), c) - p
    ok = (f_lo < -1e-9) & (f_hi > 0)
    a = np.full_like(p, lo)
    b = np.full_like(p, hi)
    for _ in range(iters):
        m = 0.5 * (a + b)
        fm = engine.price(model, s, k, t, rr, qq, m, c) - p
        up = fm < 0
        a = np.where(up, m, a)
        b = np.where(up, b, m)
    sol = np.where(ok, 0.5 * (a + b), np.nan)
    out[valid] = sol
    return out
