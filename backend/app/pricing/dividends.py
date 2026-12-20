"""American options with DISCRETE cash dividends (escrowed-dividend binomial tree)
and early-exercise rules.

Escrowed model (Hull ch. 21): the tree is built on S* = S - PV(dividends paid
before expiry) with volatility sigma. At a node at time t the actual stock
price is S*_node + PV_t(dividends still to be paid before expiry), which is
used for the exercise value. European values equal BSM on S - PV(D).

Dividends: list of (time_in_years_from_now, cash_amount); only those with
0 < t < T matter.
"""
from __future__ import annotations

import math

import numpy as np

from .black_scholes import bsm_price


def pv_dividends(divs, r, t_from=0.0, t_to=math.inf):
    return sum(d * math.exp(-r * (t - t_from)) for t, d in divs if t_from < t < t_to)


def european_with_dividends(S, K, T, r, sigma, is_call, divs):
    Sx = S - pv_dividends(divs, r, 0.0, T)
    return float(bsm_price(max(Sx, 1e-9), K, T, r, 0.0, sigma, is_call))


def binomial_discrete_dividends(S, K, T, r, sigma, is_call, divs, steps=600, american=True):
    if T <= 0:
        return max(S - K, 0.0) if is_call else max(K - S, 0.0)
    divs = [(t, d) for t, d in divs if 0 < t < T and d > 0]
    S0 = S - pv_dividends(divs, r, 0.0, T)
    dt = T / steps
    u = math.exp(sigma * math.sqrt(dt))
    dn = 1 / u
    disc = math.exp(-r * dt)
    p = (math.exp(r * dt) - dn) / (u - dn)
    j = np.arange(steps + 1)
    ST = S0 * u ** (steps - 2 * j)
    vals = np.maximum(ST - K, 0.0) if is_call else np.maximum(K - ST, 0.0)
    for i in range(steps - 1, -1, -1):
        vals = disc * (p * vals[:-1] + (1 - p) * vals[1:])
        if american:
            t = i * dt
            Sstar = S0 * u ** (i - 2 * np.arange(i + 1))
            Sact = Sstar + pv_dividends(divs, r, t, T)
            ex = np.maximum(Sact - K, 0.0) if is_call else np.maximum(K - Sact, 0.0)
            vals = np.maximum(vals, ex)
    return float(vals[0])


def black_approximation(S, K, T, r, sigma, divs):
    """Black (1975) approximation for an American call: max of European values to
    expiry and to just before the last ex-dividend date."""
    cands = [european_with_dividends(S, K, T, r, sigma, True, divs)]
    inside = [t for t, _ in divs if 0 < t < T]
    if inside:
        tl = max(inside) - 1e-9
        cands.append(european_with_dividends(S, K, tl, r, sigma, True, [(t, d) for t, d in divs if t < tl]))
    return max(cands)


# ------------------------------------------------------- early-exercise rules --
def call_dividend_exercise(S, K, mid, dividend) -> bool:
    """A holder rationally exercises an ITM call on the last day before ex-dividend
    when the dividend exceeds the call's remaining time value (extrinsic)."""
    if S <= K or dividend <= 0:
        return False
    extrinsic = max(mid - (S - K), 0.0)
    return dividend > extrinsic + 1e-9


def put_at_exercise_boundary(S, K, mid, tol=0.01) -> bool:
    """An ITM American put is rationally exercised when its value has fallen to intrinsic
    (the price is at/below the early-exercise boundary of the American model)."""
    if S >= K:
        return False
    return mid - (K - S) <= tol
