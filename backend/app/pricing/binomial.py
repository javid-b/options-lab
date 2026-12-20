"""Cox-Ross-Rubinstein binomial tree for American (or European) options.

Continuous dividend yield q is supported. ``smooth=True`` averages the N- and
(N+1)-step prices, which removes most of the odd/even oscillation of CRR and
gives roughly an order of magnitude better accuracy for the same work.

This is the *precise* American model: it is used for single-contract
valuations and as the independent reference against which the fast
Barone-Adesi-Whaley approximation is validated.
"""
from __future__ import annotations

import math

import numpy as np


def _crr(S, K, T, r, q, sigma, is_call, steps, american=True, return_tree=False):
    if T <= 0:
        intrinsic = max(S - K, 0.0) if is_call else max(K - S, 0.0)
        return (intrinsic, None) if return_tree else intrinsic
    sigma = max(sigma, 1e-8)
    dt = T / steps
    u = math.exp(sigma * math.sqrt(dt))
    d = 1.0 / u
    disc = math.exp(-r * dt)
    p = (math.exp((r - q) * dt) - d) / (u - d)
    p = min(max(p, 0.0), 1.0)
    j = np.arange(steps + 1)
    ST = S * u ** (steps - 2 * j)  # j = number of down moves
    vals = np.maximum(ST - K, 0.0) if is_call else np.maximum(K - ST, 0.0)
    early = []  # keep the first three levels for Greeks
    for i in range(steps - 1, -1, -1):
        vals = disc * (p * vals[:-1] + (1 - p) * vals[1:])
        if american:
            Si = S * u ** (i - 2 * np.arange(i + 1))
            ex = np.maximum(Si - K, 0.0) if is_call else np.maximum(K - Si, 0.0)
            vals = np.maximum(vals, ex)
        if i <= 2:
            early.append((i, vals.copy()))
    if return_tree:
        return float(vals[0]), {"levels": dict(early), "u": u, "d": d, "dt": dt}
    return float(vals[0])


def binomial_price(S, K, T, r, q, sigma, is_call, steps=500, american=True, smooth=True):
    S, K, T, r, q, sigma = float(S), float(K), float(T), float(r), float(q), float(sigma)
    if smooth and T > 0:
        a = _crr(S, K, T, r, q, sigma, is_call, steps, american)
        b = _crr(S, K, T, r, q, sigma, is_call, steps + 1, american)
        return 0.5 * (a + b)
    return _crr(S, K, T, r, q, sigma, is_call, steps, american)


def binomial_greeks(S, K, T, r, q, sigma, is_call, steps=500, american=True):
    """Delta/gamma/theta read from the tree; vega/rho by central bump-and-reprice.

    Units match black_scholes.bsm_greeks (theta per calendar day, vega and rho
    per 1 percentage point)."""
    S, K, T, r, q, sigma = float(S), float(K), float(T), float(r), float(q), float(sigma)
    if T <= 0:
        itm = (S > K) if is_call else (S < K)
        return {"delta": (1.0 if is_call else -1.0) if itm else 0.0,
                "gamma": 0.0, "theta": 0.0, "vega": 0.0, "rho": 0.0}
    steps = max(steps, 3)
    _, tree = _crr(S, K, T, r, q, sigma, is_call, steps, american, return_tree=True)
    u, d, dt = tree["u"], tree["d"], tree["dt"]
    lv = tree["levels"]
    f1u, f1d = lv[1][0], lv[1][1]
    f2uu, f2ud, f2dd = lv[2][0], lv[2][1], lv[2][2]
    S1u, S1d = S * u, S * d
    S2uu, S2dd = S * u * u, S * d * d
    delta = (f1u - f1d) / (S1u - S1d)
    gamma = ((f2uu - f2ud) / (S2uu - S) - (f2ud - f2dd) / (S - S2dd)) / (0.5 * (S2uu - S2dd))
    theta_year = (f2ud - lv[0][0]) / (2 * dt)
    hv = 0.01
    vega = (binomial_price(S, K, T, r, q, sigma + hv, is_call, steps, american)
            - binomial_price(S, K, T, r, q, max(sigma - hv, 1e-4), is_call, steps, american)) / 2.0
    hr = 0.0025
    rho = (binomial_price(S, K, T, r + hr, q, sigma, is_call, steps, american)
           - binomial_price(S, K, T, r - hr, q, sigma, is_call, steps, american)) / (2 * hr) / 100.0
    return {"delta": delta, "gamma": gamma, "theta": theta_year / 365.0, "vega": vega, "rho": rho}
