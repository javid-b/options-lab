"""Barone-Adesi & Whaley (1987) quadratic approximation for American options.

Fully numpy-vectorised (Newton iteration for the critical price is run on whole
arrays), so it is fast enough for scenario grids and Monte Carlo revaluation.
Formulation follows E.G. Haug, "The Complete Guide to Option Pricing
Formulas", 2nd ed., section 3.1.3, with cost of carry b = r - q.

Accuracy is validated in tests against a 2,000-step CRR tree.
"""
from __future__ import annotations

import numpy as np

from .black_scholes import MIN_SIGMA, MIN_T, bsm_price, norm_cdf, norm_pdf

_MAX_ITER = 60
_TOL = 1e-7


def _mk(r, sigma, T):
    """2r / (sigma^2 * (1 - e^{-rT})) with the r -> 0 limit 2 / (sigma^2 T)."""
    small = np.abs(r) < 1e-10
    denom = -np.expm1(-r * T)
    with np.errstate(divide="ignore", invalid="ignore"):
        val = 2.0 * r / (sigma * sigma * denom)
    return np.where(small, 2.0 / (sigma * sigma * T), val)


def _call_critical(K, T, r, b, sigma):
    N = 2.0 * b / sigma ** 2
    M = 2.0 * np.maximum(r, 1e-8) / sigma ** 2
    MK = _mk(r, sigma, T)
    q2u = (-(N - 1) + np.sqrt((N - 1) ** 2 + 4 * M)) / 2
    Su = K / (1 - 1 / q2u)
    h2 = -(b * T + 2 * sigma * np.sqrt(T)) * K / (Su - K)
    Si = K + (Su - K) * (1 - np.exp(h2))
    q2 = (-(N - 1) + np.sqrt((N - 1) ** 2 + 4 * MK)) / 2
    carry = np.exp((b - r) * T)
    vs = sigma * np.sqrt(T)
    for _ in range(_MAX_ITER):
        d1 = (np.log(Si / K) + (b + 0.5 * sigma ** 2) * T) / vs
        c = bsm_price(Si, K, T, r, r - b, sigma, True)
        rhs = c + (1 - carry * norm_cdf(d1)) * Si / q2
        lhs = Si - K
        bi = carry * norm_cdf(d1) * (1 - 1 / q2) + (1 - carry * norm_pdf(d1) / vs) / q2
        new = (K + rhs - bi * Si) / (1 - bi)
        done = np.abs(lhs - rhs) / K < _TOL
        Si = np.where(done, Si, np.maximum(new, K * (1 + 1e-9)))
        if np.all(done):
            break
    return Si, q2


def _put_critical(K, T, r, b, sigma):
    N = 2.0 * b / sigma ** 2
    M = 2.0 * np.maximum(r, 1e-8) / sigma ** 2
    MK = _mk(r, sigma, T)
    q1u = (-(N - 1) - np.sqrt((N - 1) ** 2 + 4 * M)) / 2
    Su = K / (1 - 1 / q1u)
    h1 = (b * T - 2 * sigma * np.sqrt(T)) * K / (K - Su)
    Si = Su + (K - Su) * np.exp(h1)
    q1 = (-(N - 1) - np.sqrt((N - 1) ** 2 + 4 * MK)) / 2
    carry = np.exp((b - r) * T)
    vs = sigma * np.sqrt(T)
    for _ in range(_MAX_ITER):
        d1 = (np.log(Si / K) + (b + 0.5 * sigma ** 2) * T) / vs
        p = bsm_price(Si, K, T, r, r - b, sigma, False)
        rhs = p - (1 - carry * norm_cdf(-d1)) * Si / q1
        lhs = K - Si
        bi = -carry * norm_cdf(-d1) * (1 - 1 / q1) - (1 + carry * norm_pdf(-d1) / vs) / q1
        new = (K - rhs + bi * Si) / (1 + bi)
        done = np.abs(lhs - rhs) / K < _TOL
        Si = np.where(done, Si, np.clip(new, 1e-9 * K, K * (1 - 1e-9)))
        if np.all(done):
            break
    return Si, q1


def baw_price(S, K, T, r, q, sigma, is_call):
    arrs = np.broadcast_arrays(*[np.asarray(x, dtype=float) for x in (S, K, T, r, q, sigma)],
                               np.asarray(is_call, dtype=bool))
    shape = arrs[0].shape
    S, K, T, r, q, sigma = [np.atleast_1d(a).ravel().astype(float) for a in arrs[:6]]
    is_call = np.atleast_1d(arrs[6]).ravel()
    out = np.atleast_1d(bsm_price(S, K, T, r, q, sigma, is_call)).astype(float).copy()
    active = (T > MIN_T) & (sigma > MIN_SIGMA)
    b = r - q

    # Calls: early exercise only possible when b < r (q > 0)
    cm = active & is_call & (b < r - 1e-12)
    if np.any(cm):
        Sc, Kc, Tc, rc, bc, vc = S[cm], K[cm], T[cm], r[cm], b[cm], sigma[cm]
        Sstar, q2 = _call_critical(Kc, Tc, rc, bc, vc)
        d1 = (np.log(Sstar / Kc) + (bc + 0.5 * vc ** 2) * Tc) / (vc * np.sqrt(Tc))
        A2 = (Sstar / q2) * (1 - np.exp((bc - rc) * Tc) * norm_cdf(d1))
        euro = bsm_price(Sc, Kc, Tc, rc, rc - bc, vc, True)
        val = np.where(Sc < Sstar, euro + A2 * (Sc / Sstar) ** q2, Sc - Kc)
        out[cm] = np.maximum(val, out[cm])

    # Puts: early exercise possible whenever r > 0
    pm = active & (~is_call) & (r > 1e-12)
    if np.any(pm):
        Sp, Kp, Tp, rp, bp, vp = S[pm], K[pm], T[pm], r[pm], b[pm], sigma[pm]
        Sss, q1 = _put_critical(Kp, Tp, rp, bp, vp)
        d1 = (np.log(Sss / Kp) + (bp + 0.5 * vp ** 2) * Tp) / (vp * np.sqrt(Tp))
        A1 = -(Sss / q1) * (1 - np.exp((bp - rp) * Tp) * norm_cdf(-d1))
        euro = bsm_price(Sp, Kp, Tp, rp, rp - bp, vp, False)
        val = np.where(Sp > Sss, euro + A1 * (Sp / Sss) ** q1, Kp - Sp)
        out[pm] = np.maximum(val, out[pm])

    intrinsic = np.where(is_call, np.maximum(S - K, 0.0), np.maximum(K - S, 0.0))
    res = np.maximum(out, intrinsic).reshape(shape)
    return res


def baw_greeks(S, K, T, r, q, sigma, is_call):
    """Finite-difference Greeks on the BAW price (same units as bsm_greeks)."""
    S, K, T, r, q, sigma = [np.asarray(x, dtype=float) for x in (S, K, T, r, q, sigma)]
    hS = np.maximum(S * 1e-3, 1e-4)
    p0 = baw_price(S, K, T, r, q, sigma, is_call)
    pu = baw_price(S + hS, K, T, r, q, sigma, is_call)
    pd = baw_price(S - hS, K, T, r, q, sigma, is_call)
    delta = (pu - pd) / (2 * hS)
    gamma = (pu - 2 * p0 + pd) / (hS ** 2)
    dT = 1.0 / 365.0
    Tm = np.maximum(T - dT, 0.0)
    theta = baw_price(S, K, Tm, r, q, sigma, is_call) - p0  # per calendar day
    theta = np.where(T > MIN_T, theta, 0.0)
    hv = 0.005
    vega = (baw_price(S, K, T, r, q, sigma + hv, is_call)
            - baw_price(S, K, T, r, q, np.maximum(sigma - hv, 1e-4), is_call)) / (2 * hv) / 100.0
    hr = 0.0025
    rho = (baw_price(S, K, T, r + hr, q, sigma, is_call)
           - baw_price(S, K, T, r - hr, q, sigma, is_call)) / (2 * hr) / 100.0
    return {"delta": delta, "gamma": gamma, "theta": theta, "vega": vega, "rho": rho}
