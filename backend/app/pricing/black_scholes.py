"""Black-Scholes-Merton pricing for European options with continuous dividend yield.

Conventions used throughout the pricing package
------------------------------------------------
S      underlying price
K      strike
T      time to expiration in years (calendar days / 365)
r      continuously compounded risk-free rate (0.045 = 4.5%)
q      continuous dividend yield (0.013 = 1.3%)
sigma  annualised volatility (0.20 = 20%)

Greek units returned by ``bsm_greeks``:
    delta  dV/dS                      (per $1 move in the underlying)
    gamma  d2V/dS2                    (per $1)
    theta  dV/dt per CALENDAR DAY     (negative = decay)
    vega   dV/dsigma per 1 vol point  (sigma +0.01)
    rho    dV/dr per 1 percentage point (r +0.01)

All functions are numpy-vectorised; scalars and arrays broadcast together.
"""
from __future__ import annotations

import numpy as np
from scipy.special import ndtr

SQRT_2PI = np.sqrt(2.0 * np.pi)
MIN_T = 1e-10
MIN_SIGMA = 1e-8


def norm_pdf(x):
    return np.exp(-0.5 * np.asarray(x, dtype=float) ** 2) / SQRT_2PI


def norm_cdf(x):
    return ndtr(x)


def _arr(*xs):
    return [np.asarray(x, dtype=float) for x in xs]


def d1_d2(S, K, T, r, q, sigma):
    S, K, T, r, q, sigma = _arr(S, K, T, r, q, sigma)
    Tc = np.maximum(T, MIN_T)
    sc = np.maximum(sigma, MIN_SIGMA)
    vsqrt = sc * np.sqrt(Tc)
    with np.errstate(divide="ignore", invalid="ignore"):
        d1 = (np.log(S / K) + (r - q + 0.5 * sc * sc) * Tc) / vsqrt
    d2 = d1 - vsqrt
    return d1, d2


def bsm_price(S, K, T, r, q, sigma, is_call):
    """Theoretical European price. At T<=0 returns intrinsic value."""
    S, K, T, r, q, sigma = _arr(S, K, T, r, q, sigma)
    is_call = np.asarray(is_call, dtype=bool)
    d1, d2 = d1_d2(S, K, T, r, q, sigma)
    Tc = np.maximum(T, 0.0)
    df_r = np.exp(-r * Tc)
    df_q = np.exp(-q * Tc)
    call = S * df_q * norm_cdf(d1) - K * df_r * norm_cdf(d2)
    put = K * df_r * norm_cdf(-d2) - S * df_q * norm_cdf(-d1)
    price = np.where(is_call, call, put)
    intrinsic = np.where(is_call, np.maximum(S - K, 0.0), np.maximum(K - S, 0.0))
    expired = T <= MIN_T
    # Zero vol: deterministic forward, discounted
    zero_vol = sigma <= MIN_SIGMA
    fwd_call = np.maximum(S * df_q - K * df_r, 0.0)
    fwd_put = np.maximum(K * df_r - S * df_q, 0.0)
    price = np.where(zero_vol, np.where(is_call, fwd_call, fwd_put), price)
    price = np.where(expired, intrinsic, price)
    return np.maximum(price, 0.0)


def bsm_greeks(S, K, T, r, q, sigma, is_call):
    """Analytic BSM Greeks (units documented in module docstring)."""
    S, K, T, r, q, sigma = _arr(S, K, T, r, q, sigma)
    is_call = np.asarray(is_call, dtype=bool)
    Tc = np.maximum(T, MIN_T)
    sc = np.maximum(sigma, MIN_SIGMA)
    d1, d2 = d1_d2(S, K, T, r, q, sigma)
    sqrtT = np.sqrt(Tc)
    df_r = np.exp(-r * Tc)
    df_q = np.exp(-q * Tc)
    pdf1 = norm_pdf(d1)

    delta = np.where(is_call, df_q * norm_cdf(d1), df_q * (norm_cdf(d1) - 1.0))
    gamma = df_q * pdf1 / (S * sc * sqrtT)
    vega = S * df_q * pdf1 * sqrtT  # per 1.00 vol
    theta_call = (-S * df_q * pdf1 * sc / (2 * sqrtT)
                  - r * K * df_r * norm_cdf(d2) + q * S * df_q * norm_cdf(d1))
    theta_put = (-S * df_q * pdf1 * sc / (2 * sqrtT)
                 + r * K * df_r * norm_cdf(-d2) - q * S * df_q * norm_cdf(-d1))
    theta = np.where(is_call, theta_call, theta_put)  # per year
    rho = np.where(is_call, K * Tc * df_r * norm_cdf(d2), -K * Tc * df_r * norm_cdf(-d2))

    expired = T <= MIN_T
    itm = np.where(is_call, S > K, S < K)
    delta = np.where(expired, np.where(itm, np.where(is_call, 1.0, -1.0), 0.0), delta)
    zero = np.zeros_like(delta)
    gamma = np.where(expired, zero, gamma)
    vega = np.where(expired, zero, vega)
    theta = np.where(expired, zero, theta)
    rho = np.where(expired, zero, rho)
    return {
        "delta": delta,
        "gamma": gamma,
        "theta": theta / 365.0,
        "vega": vega / 100.0,
        "rho": rho / 100.0,
    }
