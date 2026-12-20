"""Strategy Comparison Laboratory.

All candidate strategies are evaluated with IDENTICAL inputs: underlying,
starting price, horizon, real-world expectation, implied-vol assumption,
capital and the same simulated paths (same seed and path indices).

Expectation model (user's view)
    The user states an expected underlying move over the horizon (e.g. +10% in
    30 days) and a volatility for the distribution of outcomes. The terminal
    price is lognormal with E[S_H] = S_0 x (1 + move), i.e. a real-world drift
    mu = ln(1 + move)/H + q. Expected P&L and probability of profit are
    computed under this distribution (analytically, by integration) AND under
    simulated paths (Monte Carlo with the selected regime/model).
    Model-based risk-neutral POP (drift = r) is reported alongside for reference.

Ranking criteria
    highest_expected_return   E[P&L] at horizon (expectation distribution)
    lowest_max_loss           least negative max loss (unlimited ranks last)
    highest_pop               P(P&L > 0) under the expectation distribution
    best_risk_reward          E[P&L] / |expected shortfall (worst 5% mean, MC)|
    best_return_on_capital    E[P&L] / capital required (buying-power effect)
    lowest_capital            capital required (buying-power effect)
A higher POP does not make a strategy better: the table always shows loss size
(max loss, 5th percentile, expected shortfall) next to POP.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
from scipy.special import ndtr

from ..simulation import montecarlo
from ..strategy.analytics import analyze
from ..strategy.legs import Leg, entry_cost, strategy_pnl
from ..strategy.margin import strategy_requirement

MOVES = [-0.20, -0.15, -0.10, -0.05, 0.0, 0.05, 0.10, 0.15, 0.20]


def expectation_stats(legs, S0, today, horizon, r, q, sigma, move, model, iv_change, fees):
    T = max((horizon - today).days, 1) / 365.0
    mu = math.log(1 + move) / T + q
    m = math.log(S0) + (mu - q - 0.5 * sigma ** 2) * T
    s = sigma * math.sqrt(T)
    z = np.linspace(-8, 8, 4001)
    edges = np.exp(m + s * z)
    mids = np.sqrt(edges[:-1] * edges[1:])
    probs = np.diff(ndtr(z))
    probs = probs / probs.sum()
    pnl = strategy_pnl(legs, mids, horizon, r, q, model, iv_change, fees)
    return {"expected_pnl": float((probs * pnl).sum()), "pop": float(probs[pnl > 0].sum()), "drift": mu}


def compare(candidates: list[dict], S0: float, today: date, r: float, q: float, expectation: dict,
            sim_config: dict, model: str = "baw", n_paths: int = 2000, capital: float = 100000.0,
            short_put_mode: str = "cash_secured", fees_per_contract: float = 0.68) -> dict:
    horizon = expectation.get("horizon")
    horizon = date.fromisoformat(horizon) if isinstance(horizon, str) else (
        horizon or today + timedelta(days=int(expectation.get("horizon_days", 30))))
    move = float(expectation.get("move", 0.0))
    sigma = float(expectation.get("volatility", 0.2))
    iv_change = float(expectation.get("iv_change", 0.0))
    results = []
    price_grid = np.linspace(S0 * 0.7, S0 * 1.3, 121)
    for c in candidates:
        legs: list[Leg] = c["legs"]
        name = c["name"]
        contracts = sum(l.quantity for l in legs if l.kind == "option")
        fees = fees_per_contract * contracts * 2  # open + close estimate
        option_exps = [l.expiration for l in legs if l.kind == "option"]
        h = min([horizon] + option_exps) if option_exps and min(option_exps) < horizon else horizon
        warn = []
        if h != horizon:
            warn.append(f"A leg expires before the horizon; evaluated at {h.isoformat()} for "
                        f"distribution metrics, expired legs at intrinsic.")
        req = strategy_requirement(legs, S0, [l.entry_price for l in legs], short_put_mode)
        capital_req = max(req["requirement"] + entry_cost(legs) + fees / 2, 1e-9)
        a = analyze(legs, S0, today, r, q, model, fees=fees, capital_required=capital_req)
        ex = expectation_stats(legs, S0, today, horizon, r, q, sigma, move, model, iv_change, fees)
        scen = [float(strategy_pnl(legs, np.array([S0 * (1 + mv)]), horizon, r, q, model, iv_change, fees)[0])
                for mv in MOVES]
        span = (horizon - today).days
        # IV has no effect on value at expiration, so sensitivity is measured at mid-horizon,
        # with the underlying halfway (geometrically) to the expected target.
        mid_d = today + timedelta(days=max(span // 2, 1))
        mid_S = np.array([S0 * (1 + move) ** 0.5])
        iv_sens = {f"{d:+.0%}": float(strategy_pnl(legs, mid_S, mid_d, r, q, model, d, fees)[0])
                   for d in (-0.10, 0.0, 0.10)}
        over_time = []
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            d = today + timedelta(days=round(span * frac))
            S_t = S0 * (1 + move) ** frac
            over_time.append({"date": d.isoformat(), "fraction": frac, "price": S_t,
                              "pnl": float(strategy_pnl(legs, np.array([S_t]), d, r, q, model,
                                                        iv_change * frac, fees)[0])})
        curve = strategy_pnl(legs, price_grid, horizon, r, q, model, iv_change, fees)
        mc = montecarlo.run(legs, sim_config, today, r, model, horizon=horizon, n_paths=n_paths, capital=capital,
                            valuation_points=10, sample_paths=0, fees=fees)
        fp = np.array(mc["final_pnl_sample"])
        tail = np.sort(fp)[: max(1, int(0.05 * len(fp)))]
        es5 = float(tail.mean())
        st = mc["stats"]
        results.append({
            "name": name, "template_id": c.get("template_id"),
            "legs": [l.to_dict() for l in legs],
            "net_premium": a["net_premium"], "capital_required": capital_req, "requirement": req["requirement"],
            "exceeds_capital": capital_req > capital,
            "max_profit": a["max_profit"], "max_loss": a["max_loss"], "unlimited_profit": a["unlimited_profit"],
            "unlimited_loss": a["unlimited_loss"], "breakevens": a["breakevens"],
            "pop_risk_neutral": a["probability_of_profit"], "pop_expectation": ex["pop"],
            "expected_pnl": ex["expected_pnl"], "expected_roc": ex["expected_pnl"] / capital_req,
            "mc": {"mean_pnl": st["mean_pnl"], "median_pnl": st["median_pnl"], "pop": st["probability_of_profit"],
                   "p5": st["percentiles"]["p5"], "p95": st["percentiles"]["p95"], "worst": st["worst"],
                   "best": st["best"], "expected_shortfall_5": es5,
                   "prob_loss_gt_10pct_capital": st["prob_loss_gt_10pct_capital"],
                   "histogram": mc["histograms"]["pnl"]},
            "risk_reward": (ex["expected_pnl"] / abs(es5)) if es5 < 0 else None,
            "scenario_pnl": scen, "iv_sensitivity": iv_sens, "iv_sensitivity_date": mid_d.isoformat(),
            "iv_sensitivity_price": float(mid_S[0]), "over_time": over_time,
            "curve": np.asarray(curve).round(2).tolist(), "fees_estimate": fees, "warnings": warn,
            "greeks": a["greeks"],
        })

    def rank(key, reverse, val):
        order = sorted(range(len(results)), key=lambda i: val(results[i]), reverse=reverse)
        return [results[i]["name"] for i in order]

    big = 1e18
    rankings = {
        "highest_expected_return": rank("expected_pnl", True, lambda x: x["expected_pnl"]),
        "lowest_max_loss": rank("max_loss", True, lambda x: -big if x["unlimited_loss"] else x["max_loss"]),
        "highest_pop": rank("pop", True, lambda x: x["pop_expectation"]),
        "best_risk_reward": rank("rr", True, lambda x: x["risk_reward"] if x["risk_reward"] is not None else big),
        "best_return_on_capital": rank("roc", True, lambda x: x["expected_roc"]),
        "lowest_capital": rank("cap", False, lambda x: x["capital_required"]),
    }
    return {"inputs": {"spot": S0, "today": today.isoformat(), "horizon": horizon.isoformat(), "move": move,
                       "volatility": sigma, "iv_change": iv_change, "r": r, "q": q, "capital": capital,
                       "n_paths": n_paths, "seed": sim_config.get("seed"), "model": model},
            "moves": MOVES, "price_grid": price_grid.round(4).tolist(), "results": results, "rankings": rankings,
            "notes": ["Expected P&L / POP (expectation) use a lognormal distribution with mean equal to your "
                      "expected move and the stated volatility.",
                      "MC columns use identical simulated paths (same seed) for every strategy.",
                      "Risk/reward = expected P&L / |expected shortfall of the worst 5% of MC outcomes|.",
                      "Higher probability of profit is not automatically better: check max loss, P5 and "
                      "expected shortfall."]}
