"""Strategy risk/reward analytics.

Two evaluation regimes
----------------------
1. ``exact``: every option leg shares one expiration. The expiration payoff is
   piecewise-linear with kinks only at strikes, so max profit, max loss and
   breakevens are computed exactly (no grid approximation).
2. ``model_front_expiry``: legs have different expirations (calendars,
   diagonals). P&L is evaluated at the FRONT expiration: front legs at
   intrinsic value, later legs revalued with the pricing model at their own IV.
   Results are therefore model estimates and labelled as such.

Unlimited profit/loss is detected from the asymptotic slope for S -> infinity
(net call contracts + shares). Downside is always bounded because S >= 0.

Probability of profit (POP)
---------------------------
POP = P(P&L at the evaluation date > 0) under a LOGNORMAL distribution of the
underlying price:  ln(S_T/S_0) ~ N((mu - q - sigma^2/2) T, sigma^2 T).
  * mu defaults to the risk-free rate r (risk-neutral measure). The caller may
    pass a real-world expected return instead.
  * sigma defaults to the |vega|-weighted average implied vol of the legs.
POP is NOT inferred from delta. It is a model estimate, not a guarantee.
"""
from __future__ import annotations

import math
from datetime import date

import numpy as np
from scipy.special import ndtr

from .legs import Leg, entry_cost, leg_price, position_greeks, strategy_pnl, year_fraction
from ..pricing import engine

INF_TOL = 1e-9


def option_legs(legs):
    return [l for l in legs if l.kind == "option"]


def is_single_expiry(legs) -> bool:
    return len({l.expiration for l in option_legs(legs)}) <= 1


def eval_date(legs, today: date) -> date:
    exps = [l.expiration for l in option_legs(legs)]
    return min(exps) if exps else today


def asymptotic_slope(legs) -> float:
    """dP&L/dS as S -> infinity (calls and stock only; puts vanish)."""
    s = 0.0
    for l in legs:
        if l.kind == "stock" or l.is_call:
            s += l.units
    return s


def expiry_payoff(legs, S):
    """P&L at a common expiration (all options at intrinsic), before fees."""
    S = np.asarray(S, dtype=float)
    total = np.zeros_like(S)
    for l in legs:
        if l.kind == "stock":
            v = S
        elif l.is_call:
            v = np.maximum(S - l.strike, 0.0)
        else:
            v = np.maximum(l.strike - S, 0.0)
        total = total + l.units * v
    return total - entry_cost(legs)


def _exact_extremes(legs, fees):
    strikes = sorted({float(l.strike) for l in option_legs(legs)})
    knots = np.array([0.0] + strikes)
    vals = expiry_payoff(legs, knots) - fees
    slope = asymptotic_slope(legs)
    unl_profit = slope > INF_TOL
    unl_loss = slope < -INF_TOL
    max_profit = None if unl_profit else float(vals.max())
    max_loss = None if unl_loss else float(vals.min())
    # Breakevens. Extend with one point on the right ray so the last segment
    # carries the asymptotic slope, then find sign changes of the linear pieces.
    xs = list(knots)
    ys = list(vals)
    last_k, last_v = knots[-1], vals[-1]
    if abs(slope) > INF_TOL and last_v * slope < 0:
        xs.append(last_k - last_v / slope)
        ys.append(0.0)
    xs.append(xs[-1] + max(1.0, xs[-1]))
    ys.append(ys[-1] + slope * (xs[-1] - xs[-2]))
    bes = []
    eps = 1e-9
    for i in range(len(xs) - 1):
        a, b, fa, fb = xs[i], xs[i + 1], ys[i], ys[i + 1]
        if (fa < -eps and fb > eps) or (fa > eps and fb < -eps):
            bes.append(a + (b - a) * (-fa) / (fb - fa))
        elif abs(fb) <= eps and i + 2 < len(xs):
            fn = ys[i + 2]
            if (fa < -eps and fn > eps) or (fa > eps and fn < -eps):
                bes.append(b)
    bes = sorted({round(float(x), 6) for x in bes if x > 0})
    return max_profit, max_loss, unl_profit, unl_loss, bes, knots, vals


def _grid(S0, legs, n=1201):
    strikes = [l.strike for l in option_legs(legs)] or [S0]
    hi = max(max(strikes), S0) * 4.0
    g = np.unique(np.concatenate([np.linspace(1e-6, hi, n), np.array(strikes, dtype=float),
                                  S0 * np.exp(np.linspace(-3, 1.4, 600))]))
    return g


def lognormal_params(S0, T, mu, q, sigma):
    m = math.log(S0) + (mu - q - 0.5 * sigma * sigma) * T
    s = sigma * math.sqrt(max(T, 1e-12))
    return m, s


def lognormal_cdf(x, m, s):
    x = np.asarray(x, dtype=float)
    with np.errstate(divide="ignore"):
        return np.where(x <= 0, 0.0, ndtr((np.log(np.maximum(x, 1e-300)) - m) / s))


def default_pop_sigma(legs, S0, today, r, q, model="bsm") -> float:
    """|vega|-weighted average leg IV (falls back to simple average)."""
    w, tot = 0.0, 0.0
    ivs = []
    for l in option_legs(legs):
        iv = l.iv or 0.30
        ivs.append(iv)
        T = year_fraction(today, l.expiration)
        if T <= 0:
            continue
        v = abs(float(engine.greeks("bsm", S0, l.strike, T, r, q, iv, l.is_call)["vega"])) * l.quantity
        w += v
        tot += v * iv
    if w > 0:
        return tot / w
    return float(np.mean(ivs)) if ivs else 0.25


def probability_of_profit(legs, S0, today, r, q, sigma, mu=None, model="baw", fees=0.0,
                          iv_shift=0.0):
    """Returns (pop, expected_pnl, details). See module docstring for methodology."""
    mu = r if mu is None else mu
    ev = eval_date(legs, today)
    T = year_fraction(today, ev)
    if not option_legs(legs) or T <= 0:
        pnl_now = float(strategy_pnl(legs, S0, today, r, q, model, iv_shift, fees))
        return (1.0 if pnl_now > 0 else 0.0), pnl_now, {"horizon_years": 0.0}
    m, s = lognormal_params(S0, T, mu, q, sigma)
    # Integrate over a fine log-space grid: bin probabilities from CDF differences.
    z = np.linspace(-9, 9, 6001)
    edges = np.exp(m + s * z)
    mids = np.sqrt(edges[:-1] * edges[1:])
    probs = np.diff(ndtr(z))
    if is_single_expiry(legs):
        pnl = expiry_payoff(legs, mids) - fees
    else:
        pnl = strategy_pnl(legs, mids, ev, r, q, model, iv_shift, fees)
    pop = float(probs[pnl > 0].sum() / probs.sum())
    exp_pnl = float((probs * pnl).sum() / probs.sum())
    if is_single_expiry(legs):
        # Exact POP from breakeven intervals (piecewise-linear payoff).
        _, _, _, _, bes, _, _ = _exact_extremes(legs, fees)
        pts = [0.0] + bes + [math.inf]
        pop_exact = 0.0
        for a, b in zip(pts[:-1], pts[1:]):
            mid = (a + b) / 2 if math.isfinite(b) else (a * 2 + 1)
            if expiry_payoff(legs, mid) - fees > 0:
                pop_exact += float(lognormal_cdf(b if math.isfinite(b) else 1e300, m, s)
                                   - lognormal_cdf(a, m, s))
        pop = pop_exact
    return pop, exp_pnl, {"horizon_years": T, "mu": mu, "sigma": sigma, "eval_date": ev.isoformat(),
                          "distribution": "lognormal"}


def worst_case(legs: list[Leg], S0: float, today: date, r: float, q: float, model: str = "baw"):
    """(max_loss, unlimited, method) relative to the legs' entry prices, without the full analysis."""
    if not option_legs(legs):
        slope = asymptotic_slope(legs)
        if slope < -INF_TOL:
            return None, True, "exact"
        return float(min(0.0, expiry_payoff(legs, np.array([0.0]))[0])), False, "exact"
    if is_single_expiry(legs):
        _, ml, _, ul, _, _, _ = _exact_extremes(legs, 0.0)
        return ml, bool(ul), "exact"
    slope = asymptotic_slope(legs)
    if slope < -INF_TOL:
        return None, True, "model_front_expiry"
    g = _grid(S0, legs, 600)
    pnl = strategy_pnl(legs, g, eval_date(legs, today), r, q, model)
    return float(pnl.min()), False, "model_front_expiry"


def analyze(legs: list[Leg], S0: float, today: date, r: float, q: float, model: str = "baw",
            fees: float = 0.0, pop_sigma: float | None = None, pop_mu: float | None = None,
            capital_required: float | None = None, curve_range: float = 0.5,
            curve_points: int = 241) -> dict:
    """Full risk/reward profile of a strategy."""
    if not legs:
        raise ValueError("strategy has no legs")
    single = is_single_expiry(legs)
    net = entry_cost(legs)
    ev = eval_date(legs, today)
    if single:
        mp, ml, up, ul, bes, _, _ = _exact_extremes(legs, fees)
        method = "exact"
    else:
        g = _grid(S0, legs)
        pnl = strategy_pnl(legs, g, ev, r, q, model, 0.0, fees)
        slope = asymptotic_slope(legs)
        up, ul = slope > INF_TOL, slope < -INF_TOL
        mp = None if up else float(pnl.max())
        ml = None if ul else float(pnl.min())
        sign = np.sign(pnl)
        idx = np.where(sign[:-1] * sign[1:] < 0)[0]
        bes = sorted(round(float(g[i] - pnl[i] * (g[i + 1] - g[i]) / (pnl[i + 1] - pnl[i])), 4) for i in idx)
        method = "model_front_expiry"

    sigma = pop_sigma if pop_sigma else default_pop_sigma(legs, S0, today, r, q)
    pop, exp_pnl, pop_info = probability_of_profit(legs, S0, today, r, q, sigma, pop_mu, model, fees)

    lo, hi = S0 * (1 - curve_range), S0 * (1 + curve_range)
    strikes = [l.strike for l in option_legs(legs) if lo < l.strike < hi]
    xs = np.unique(np.concatenate([np.linspace(max(lo, 0.01), hi, curve_points), np.array(strikes, float)]))
    curve_expiry = (expiry_payoff(legs, xs) - fees) if single else strategy_pnl(legs, xs, ev, r, q, model, 0, fees)
    curve_now = strategy_pnl(legs, xs, today, r, q, model, 0, fees)

    greeks = position_greeks(legs, S0, today, r, q, model)
    reward_risk = None
    if mp is not None and ml is not None and ml < 0:
        reward_risk = mp / abs(ml)
    roc = None
    if capital_required and capital_required > 0 and mp is not None:
        roc = mp / capital_required
    return {
        "method": method,
        "evaluation_date": ev.isoformat(),
        "net_premium": net,            # >0 debit, <0 credit
        "net_premium_type": "debit" if net > 0 else ("credit" if net < 0 else "even"),
        "fees": fees,
        "max_profit": mp, "max_loss": ml,
        "unlimited_profit": bool(up), "unlimited_loss": bool(ul),
        "breakevens": bes,
        "reward_to_risk": reward_risk,
        "probability_of_profit": pop,
        "expected_pnl": exp_pnl,
        "pop_methodology": {
            **pop_info,
            "description": ("Lognormal terminal distribution of the underlying at the evaluation date; "
                            "drift = %s; volatility = %s. Model estimate, not a guarantee." % (
                                "risk-free rate (risk-neutral)" if pop_mu is None else f"{pop_mu:.2%} (user real-world)",
                                f"{sigma:.2%}" + (" (|vega|-weighted leg IV)" if not pop_sigma else " (user)"))),
        },
        "capital_required": capital_required,
        "return_on_capital": roc,
        "greeks": greeks,
        "curve": {"price": xs.tolist(), "pnl_expiry": np.asarray(curve_expiry).tolist(),
                  "pnl_now": np.asarray(curve_now).tolist()},
    }
