"""Portfolio risk analytics.

* Return statistics from historical daily closes (aligned on common dates):
  annualised volatility, correlation matrix, beta to a benchmark.
* Beta-weighted delta: sum_i delta_i x S_i x beta_i / S_bench (benchmark-equivalent shares).
* Correlated stress: the benchmark moves by m; each underlying moves beta_i x m; implied vols
  shift additively by the chosen points. Positions are fully revalued with the pricing model.
* Historical scenarios: each underlying's actual return over a past window (or beta x the
  benchmark return when its history is missing) and the relative change of a volatility index
  (^VIX by default) applied to every option's IV.
* Value-at-Risk / expected shortfall:
    full revaluation Monte Carlo: correlated normal log-returns over the horizon (zero mean,
    historical vols/correlations), every leg repriced at the horizon date with IV unchanged;
    delta-normal: z x sqrt(d' Sigma d) with d = dollar deltas.
Limitations: IVs are held constant in VaR; stresses are instantaneous unless days_forward > 0.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
from scipy.special import ndtri

from ..pricing import engine
from ..strategy.legs import IV_FLOOR, Leg, year_fraction

HISTORICAL_SCENARIOS = [
    {"id": "covid_crash", "name": "COVID crash", "start": "2020-02-19", "end": "2020-03-23"},
    {"id": "covid_rebound", "name": "2020 rebound", "start": "2020-03-23", "end": "2020-06-08"},
    {"id": "volmageddon", "name": "Feb 2018 'Volmageddon'", "start": "2018-02-01", "end": "2018-02-08"},
    {"id": "q4_2018", "name": "Q4 2018 sell-off", "start": "2018-09-20", "end": "2018-12-24"},
    {"id": "bear_2022", "name": "2022 bear market", "start": "2022-01-03", "end": "2022-10-12"},
    {"id": "aug_2024", "name": "Aug 2024 volatility spike", "start": "2024-07-16", "end": "2024-08-05"},
]


def _close_on_or_before(series: list[tuple[date, float]], d: date):
    v = None
    for dd, c in series:
        if dd <= d:
            v = c
        else:
            break
    return v


def return_stats(closes: dict[str, list[tuple[date, float]]], benchmark: str | None, lookback: int = 252) -> dict:
    syms = [s for s, v in closes.items() if len(v) > 30]
    if not syms:
        return {"symbols": [], "vol": {}, "corr": [], "beta": {}, "n_obs": 0}
    common = set.intersection(*[set(d for d, _ in closes[s]) for s in syms])
    dates = sorted(common)[-(lookback + 1):]
    mat = np.array([[dict(closes[s])[d] for d in dates] for s in syms], float)
    lr = np.diff(np.log(mat), axis=1)
    vol = lr.std(axis=1, ddof=1) * math.sqrt(252)
    corr = np.corrcoef(lr) if len(syms) > 1 else np.array([[1.0]])
    beta = {}
    if benchmark in syms:
        b = lr[syms.index(benchmark)]
        vb = b.var(ddof=1)
        for i, s in enumerate(syms):
            beta[s] = float(np.cov(lr[i], b, ddof=1)[0, 1] / vb) if vb > 0 else 1.0
    return {"symbols": syms, "vol": {s: float(v) for s, v in zip(syms, vol)}, "corr": corr.round(4).tolist(),
            "beta": beta, "n_obs": int(lr.shape[1]), "first": dates[0].isoformat(), "last": dates[-1].isoformat()}


def value_legs(legs: list[Leg], S, val_date: date, r: float, q: float, model: str, iv_shift=0.0, iv_mult=1.0):
    """Vectorised value (dollars) of legs for an array of underlying prices S."""
    S = np.atleast_1d(np.asarray(S, float))
    tot = np.zeros_like(S)
    for l in legs:
        if l.kind == "stock":
            tot += l.units * S
            continue
        T = year_fraction(val_date, l.expiration)
        if T <= 0:
            v = np.maximum(S - l.strike, 0) if l.is_call else np.maximum(l.strike - S, 0)
        else:
            sig = max((l.iv or 0.3) * iv_mult + iv_shift, IV_FLOOR)
            v = engine.price(model, S, l.strike, T, r, q, sig, l.is_call)
        tot += l.units * np.asarray(v, float)
    return tot


def beta_weighted_delta(delta_by_symbol: dict, spots: dict, betas: dict, bench_price: float | None) -> dict:
    dollar = sum(delta_by_symbol[s] * spots[s] * betas.get(s, 1.0) for s in delta_by_symbol)
    return {"dollar_beta_delta": dollar,
            "benchmark_equivalent_shares": (dollar / bench_price) if bench_price else None}


def correlated_stress(groups: dict, betas: dict, today: date, r: float, model: str, bench_moves, iv_shifts,
                      days_forward: int = 0) -> list[dict]:
    """groups: {sym: {"S", "q", "legs": [marked Leg]}} -> P&L matrix rows per IV shift."""
    d = today + timedelta(days=days_forward)
    base = {s: float(value_legs(g["legs"], g["S"], today, r, g["q"], model)[0]) for s, g in groups.items()}
    rows = []
    for dv in iv_shifts:
        cells = []
        for m in bench_moves:
            pnl, by = 0.0, {}
            for s, g in groups.items():
                mv = max(betas.get(s, 1.0) * m, -0.99)
                v = float(value_legs(g["legs"], g["S"] * (1 + mv), d, r, g["q"], model, dv)[0]) - base[s]
                by[s] = v
                pnl += v
            cells.append({"move": m, "pnl": pnl, "by_symbol": by})
        rows.append({"iv_shift": dv, "cells": cells})
    return rows


def historical_scenario_pnl(groups: dict, today: date, r: float, model: str, scen_returns: dict, iv_rel: float):
    tot, by = 0.0, {}
    for s, g in groups.items():
        ret = scen_returns.get(s)
        if ret is None:
            continue
        v0 = float(value_legs(g["legs"], g["S"], today, r, g["q"], model)[0])
        v1 = float(value_legs(g["legs"], g["S"] * (1 + ret), today, r, g["q"], model, 0.0, 1 + iv_rel)[0])
        by[s] = v1 - v0
        tot += v1 - v0
    return tot, by


def var_es(groups: dict, vols: dict, corr: np.ndarray, symbols: list[str], today: date, r: float, model: str,
           horizon_days: int = 1, n: int = 10000, seed: int = 7, levels=(0.95, 0.99)) -> dict:
    syms = [s for s in symbols if s in groups]
    if not syms:
        return {}
    idx = [symbols.index(s) for s in syms]
    C = np.asarray(corr, float)[np.ix_(idx, idx)]
    w, v = np.linalg.eigh(C)
    L = v @ np.diag(np.sqrt(np.clip(w, 1e-12, None)))
    sig = np.array([vols.get(s, 0.25) for s in syms]) * math.sqrt(horizon_days / 252)
    rng = np.random.default_rng(seed)
    z = rng.standard_normal((n, len(syms))) @ L.T
    lr = z * sig - 0.5 * sig ** 2
    val_date = today + timedelta(days=int(round(horizon_days * 7 / 5)))
    pnl = np.zeros(n)
    dollar_delta = np.zeros(len(syms))
    for k, s in enumerate(syms):
        g = groups[s]
        v0 = float(value_legs(g["legs"], g["S"], today, r, g["q"], model)[0])
        pnl += value_legs(g["legs"], g["S"] * np.exp(lr[:, k]), val_date, r, g["q"], model) - v0
        h = g["S"] * 1e-3
        up = float(value_legs(g["legs"], g["S"] + h, today, r, g["q"], model)[0])
        dn = float(value_legs(g["legs"], g["S"] - h, today, r, g["q"], model)[0])
        dollar_delta[k] = (up - dn) / (2 * h) * g["S"]
    cov = np.outer(sig, sig) * C
    sd_lin = float(math.sqrt(max(dollar_delta @ cov @ dollar_delta, 0.0)))
    out = {"horizon_days": horizon_days, "valuation_date": val_date.isoformat(), "n_paths": n,
           "mean_pnl": float(pnl.mean()), "levels": {}}
    for a in levels:
        q = np.quantile(pnl, 1 - a)
        tail = pnl[pnl <= q]
        out["levels"][f"{a:.0%}"] = {"var_mc": float(-q), "es_mc": float(-tail.mean()) if tail.size else float(-q),
                                     "var_delta_normal": float(ndtri(a) * sd_lin)}
    out["histogram"] = {"counts": np.histogram(pnl, bins=40)[0].tolist(),
                        "edges": np.histogram(pnl, bins=40)[1].tolist()}
    return out
