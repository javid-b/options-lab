"""Unified pricing facade.

Models
------
"bsm"       European Black-Scholes-Merton (analytic). Exact for European options;
            a lower bound for American puts / calls on dividend payers.
"baw"       Barone-Adesi-Whaley American approximation (vectorised, fast).
            DEFAULT for US equity/ETF options, which are American style.
"binomial"  CRR American tree (precise, slower; scalar inputs only).

These are *risk-neutral* valuation models. They price an option given an
assumed implied volatility; they say nothing about how the underlying will
actually move. Real-world path generation lives in ``app.simulation``.
"""
from __future__ import annotations

from typing import Literal

import numpy as np

from .baw import baw_greeks, baw_price
from .binomial import binomial_greeks, binomial_price
from .black_scholes import bsm_greeks, bsm_price

Model = Literal["bsm", "baw", "binomial"]
MODELS = ("bsm", "baw", "binomial")


def price(model: Model, S, K, T, r, q, sigma, is_call, steps: int = 400):
    if model == "bsm":
        return bsm_price(S, K, T, r, q, sigma, is_call)
    if model == "baw":
        return baw_price(S, K, T, r, q, sigma, is_call)
    if model == "binomial":
        b = np.broadcast_arrays(*[np.asarray(x, dtype=float) for x in (S, K, T, r, q, sigma)],
                                np.asarray(is_call, dtype=bool))
        flat = [x.ravel() for x in b]
        out = np.array([binomial_price(*vals[:6], bool(vals[6]), steps=steps)
                        for vals in zip(*flat)])
        return out.reshape(b[0].shape)
    raise ValueError(f"Unknown pricing model {model!r}")


def greeks(model: Model, S, K, T, r, q, sigma, is_call, steps: int = 400):
    if model == "bsm":
        return bsm_greeks(S, K, T, r, q, sigma, is_call)
    if model == "baw":
        return baw_greeks(S, K, T, r, q, sigma, is_call)
    if model == "binomial":
        b = np.broadcast_arrays(*[np.asarray(x, dtype=float) for x in (S, K, T, r, q, sigma)],
                                np.asarray(is_call, dtype=bool))
        flat = [x.ravel() for x in b]
        rows = [binomial_greeks(*vals[:6], bool(vals[6]), steps=steps) for vals in zip(*flat)]
        return {k: np.array([row[k] for row in rows]).reshape(b[0].shape) for k in
                ("delta", "gamma", "theta", "vega", "rho")}
    raise ValueError(f"Unknown pricing model {model!r}")
