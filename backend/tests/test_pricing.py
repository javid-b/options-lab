"""Pricing engine tests against published reference values.

References
----------
[Hull]  J.C. Hull, Options, Futures and Other Derivatives (8th-11th eds).
[Haug]  E.G. Haug, The Complete Guide to Option Pricing Formulas, 2nd ed.
[LS]    Longstaff & Schwartz (2001), Table 1 finite-difference American put values.
"""
import math

import numpy as np
import pytest

from app.pricing import (baw_price, binomial_greeks, binomial_price, bsm_greeks,
                         bsm_price, greeks, implied_vol, price)


# ---------------------------------------------------------------- BSM ----
def test_bsm_hull_example():
    # [Hull] Example 15.6 (13.6 in older eds): S=42, K=40, r=10%, sigma=20%, T=0.5
    c = float(bsm_price(42, 40, 0.5, 0.10, 0.0, 0.20, True))
    p = float(bsm_price(42, 40, 0.5, 0.10, 0.0, 0.20, False))
    assert round(c, 2) == 4.76
    assert round(p, 2) == 0.81


def test_bsm_haug_merton_dividend_yield():
    # [Haug] Merton (1973) example: S=100, K=95, T=0.5, r=10%, q=5%, sigma=20% -> put 2.4648
    p = float(bsm_price(100, 95, 0.5, 0.10, 0.05, 0.20, False))
    assert p == pytest.approx(2.4648, abs=5e-4)


def test_bsm_greeks_hull_example():
    # [Hull] Ch.19 running example: S=49, K=50, r=5%, sigma=20%, T=20 weeks (0.3846)
    S, K, r, v, T = 49, 50, 0.05, 0.20, 0.3846
    c = float(bsm_price(S, K, T, r, 0, v, True))
    g = {k: float(x) for k, x in bsm_greeks(S, K, T, r, 0, v, True).items()}
    assert c == pytest.approx(2.40, abs=0.01)
    assert g["delta"] == pytest.approx(0.522, abs=1e-3)
    assert g["gamma"] == pytest.approx(0.066, abs=1e-3)
    assert g["theta"] * 365 == pytest.approx(-4.31, abs=0.01)   # per year in Hull
    assert g["vega"] * 100 == pytest.approx(12.1, abs=0.05)     # per 1.00 vol in Hull
    assert g["rho"] * 100 == pytest.approx(8.91, abs=0.01)      # per 1.00 rate in Hull


@pytest.mark.parametrize("S,K,T,r,q,v", [
    (100, 100, 1, 0.05, 0.0, 0.2), (100, 120, 0.25, 0.03, 0.02, 0.35),
    (50, 40, 2, 0.01, 0.04, 0.6), (500, 480, 30 / 365, 0.045, 0.006, 0.18)])
def test_put_call_parity(S, K, T, r, q, v):
    c = float(bsm_price(S, K, T, r, q, v, True))
    p = float(bsm_price(S, K, T, r, q, v, False))
    assert c - p == pytest.approx(S * math.exp(-q * T) - K * math.exp(-r * T), abs=1e-10)


@pytest.mark.parametrize("is_call", [True, False])
def test_bsm_greeks_match_finite_differences(is_call):
    S, K, T, r, q, v = 103.0, 100.0, 0.4, 0.04, 0.015, 0.27
    g = bsm_greeks(S, K, T, r, q, v, is_call)
    P = lambda **kw: float(bsm_price(kw.get("S", S), K, kw.get("T", T), kw.get("r", r), q,
                                     kw.get("v", v), is_call))
    h = 1e-3
    assert float(g["delta"]) == pytest.approx((P(S=S + h) - P(S=S - h)) / (2 * h), abs=1e-6)
    assert float(g["gamma"]) == pytest.approx((P(S=S + h) - 2 * P() + P(S=S - h)) / h ** 2, abs=1e-4)
    assert float(g["vega"]) == pytest.approx((P(v=v + h) - P(v=v - h)) / (2 * h) / 100, abs=1e-6)
    assert float(g["rho"]) == pytest.approx((P(r=r + h) - P(r=r - h)) / (2 * h) / 100, abs=1e-6)
    assert float(g["theta"]) == pytest.approx(-(P(T=T + h) - P(T=T - h)) / (2 * h) / 365, abs=1e-6)


def test_expired_returns_intrinsic():
    assert float(bsm_price(110, 100, 0, 0.05, 0, 0.2, True)) == 10
    assert float(bsm_price(90, 100, 0, 0.05, 0, 0.2, True)) == 0
    assert float(bsm_price(90, 100, 0, 0.05, 0, 0.2, False)) == 10


# ----------------------------------------------------------- Binomial ----
def test_binomial_hull_five_step_american_put():
    # [Hull] Figure 21.4: S=50, K=50, r=10%, sigma=40%, T=5 months, 5 steps -> 4.49
    v = binomial_price(50, 50, 5 / 12, 0.10, 0.0, 0.40, False, steps=5, smooth=False)
    assert round(v, 2) == 4.49


def test_binomial_quantlib_reference():
    # [QL] QuantLib EquityOption example: S=36, K=40, r=6%, q=0, sigma=20%, T=1y American put.
    # Finite differences 4.486289 (QuantLib reference output).
    v = binomial_price(36, 40, 1.0, 0.06, 0.0, 0.20, False, steps=3000)
    assert v == pytest.approx(4.486289, abs=1.5e-3)


@pytest.mark.parametrize("S,sigma,T,expected", [
    (36, 0.2, 1, 4.478), (36, 0.2, 2, 4.840), (36, 0.4, 1, 7.101),
    (40, 0.2, 1, 2.314), (40, 0.4, 2, 6.920), (44, 0.2, 1, 1.110), (44, 0.4, 2, 5.647)])
def test_binomial_longstaff_schwartz_benchmarks(S, sigma, T, expected):
    # [LS] Table 1, K=40, r=6%. Their finite-difference grid is coarse and sits
    # ~0.005-0.008 below the converged American value, hence the 0.01 tolerance.
    v = binomial_price(S, 40, T, 0.06, 0.0, sigma, False, steps=2000)
    assert v == pytest.approx(expected, abs=0.01)


def test_binomial_european_converges_to_bsm():
    v = binomial_price(100, 105, 0.75, 0.04, 0.02, 0.3, True, steps=2000, american=False)
    assert v == pytest.approx(float(bsm_price(100, 105, 0.75, 0.04, 0.02, 0.3, True)), abs=2e-3)


def test_american_call_no_dividend_equals_european():
    am = binomial_price(100, 95, 1.0, 0.05, 0.0, 0.25, True, steps=1500)
    assert am == pytest.approx(float(bsm_price(100, 95, 1.0, 0.05, 0.0, 0.25, True)), abs=3e-3)


def test_binomial_greeks_close_to_bsm_for_european_case():
    g = binomial_greeks(100, 100, 0.5, 0.03, 0.0, 0.25, True, steps=1500, american=False)
    ref = {k: float(v) for k, v in bsm_greeks(100, 100, 0.5, 0.03, 0.0, 0.25, True).items()}
    for k, tol in [("delta", 2e-3), ("gamma", 5e-4), ("theta", 2e-4), ("vega", 2e-3), ("rho", 2e-3)]:
        assert g[k] == pytest.approx(ref[k], abs=tol), k


# ---------------------------------------------------------------- BAW ----
@pytest.mark.parametrize("S,K,T,r,q,v,is_call", [
    (100, 100, 0.25, 0.08, 0.12, 0.20, True), (110, 100, 0.25, 0.08, 0.12, 0.20, True),
    (90, 100, 0.5, 0.08, 0.04, 0.30, True), (100, 100, 0.25, 0.08, 0.0, 0.20, False),
    (90, 100, 0.5, 0.06, 0.0, 0.25, False), (36, 40, 1, 0.06, 0.0, 0.20, False),
    (500, 490, 30 / 365, 0.045, 0.006, 0.18, False), (500, 520, 45 / 365, 0.045, 0.012, 0.18, True)])
def test_baw_close_to_binomial(S, K, T, r, q, v, is_call):
    ref = binomial_price(S, K, T, r, q, v, is_call, steps=2000)
    approx = float(baw_price(S, K, T, r, q, v, is_call))
    # BAW is an approximation: expect < 1% or 3 cents error on these short/medium maturities
    assert abs(approx - ref) <= max(0.01 * ref, 0.03), (approx, ref)


def test_baw_quantlib_reference():
    # [QL] QuantLib EquityOption example, Barone-Adesi/Whaley engine: 4.459628
    assert float(baw_price(36, 40, 1.0, 0.06, 0.0, 0.20, False)) == pytest.approx(4.459628, abs=2e-4)


def test_baw_call_without_dividend_is_european():
    assert float(baw_price(100, 90, 1, 0.05, 0, 0.3, True)) == pytest.approx(
        float(bsm_price(100, 90, 1, 0.05, 0, 0.3, True)), abs=1e-12)


def test_baw_vectorised_matches_scalar():
    S = np.array([80, 90, 100, 110, 120.0])
    vec = baw_price(S, 100, 0.5, 0.05, 0.03, 0.3, False)
    sc = [float(baw_price(s, 100, 0.5, 0.05, 0.03, 0.3, False)) for s in S]
    assert np.allclose(vec, sc)


def test_american_at_least_european_and_intrinsic():
    S = np.linspace(50, 150, 21)
    for is_call in (True, False):
        am = baw_price(S, 100, 0.7, 0.05, 0.03, 0.35, is_call)
        eu = bsm_price(S, 100, 0.7, 0.05, 0.03, 0.35, is_call)
        intr = np.maximum(S - 100, 0) if is_call else np.maximum(100 - S, 0)
        assert np.all(am >= eu - 1e-10)
        assert np.all(am >= intr - 1e-10)


def test_engine_dispatch_and_greeks_shapes():
    for m in ("bsm", "baw", "binomial"):
        p = price(m, [95, 100], 100, 0.3, 0.04, 0.01, 0.25, [True, False])
        g = greeks(m, [95, 100], 100, 0.3, 0.04, 0.01, 0.25, [True, False])
        assert np.shape(p) == (2,)
        assert set(g) == {"delta", "gamma", "theta", "vega", "rho"}
        assert np.shape(g["delta"]) == (2,)


# ----------------------------------------------------------------- IV ----
def test_implied_vol_hull_example():
    # [Hull] Section 15.11: c=1.875, S=21, K=20, r=10%, T=0.25 -> sigma ~ 0.235
    iv = implied_vol(1.875, 21, 20, 0.25, 0.10, 0.0, True, model="bsm")
    assert iv == pytest.approx(0.235, abs=1e-3)


@pytest.mark.parametrize("model", ["bsm", "baw"])
@pytest.mark.parametrize("is_call", [True, False])
def test_implied_vol_round_trip(model, is_call):
    for sig in (0.08, 0.2, 0.45, 1.2):
        p = float(price(model, 100, 105, 0.3, 0.045, 0.01, sig, is_call))
        intrinsic = max(100 - 105, 0) if is_call else max(105 - 100, 0)
        if model == "baw" and p - intrinsic < 1e-6:
            # Early exercise optimal now: no time value, IV is not identifiable
            assert implied_vol(p, 100, 105, 0.3, 0.045, 0.01, is_call, model) is None
            continue
        assert implied_vol(p, 100, 105, 0.3, 0.045, 0.01, is_call, model) == pytest.approx(sig, abs=1e-5)


def test_implied_vol_rejects_arbitrage_prices():
    assert implied_vol(0.0, 100, 100, 0.5, 0.05, 0, True) is None
    assert implied_vol(5.0, 120, 100, 0.5, 0.05, 0, True) is None  # below intrinsic 20
