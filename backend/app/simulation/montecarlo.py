"""Monte Carlo engine: distribution of strategy / portfolio outcomes.

Method
------
1. Simulate real-world paths (``paths.simulate``) under the chosen regime.
2. At each valuation date, revalue every leg with the risk-neutral pricing
   model using the path's underlying price and implied-vol level.
3. Legs that expire before the horizon are settled at intrinsic value on
   their expiration date (economically equal to exercise + immediate
   liquidation of the delivered shares) and held as cash afterwards.
4. P&L = value - entry cost - fees. Drawdown is measured on the account
   equity series (capital + P&L) at the valuation dates.

All probabilities are *simulated estimates conditional on the model
assumptions*, not forecasts or guarantees.
"""
from __future__ import annotations

import math
from datetime import date

import numpy as np

from ..pricing import engine
from ..strategy.legs import IV_FLOOR, Leg, entry_cost
from .calendar import trading_days_between
from .paths import simulate

BATCH = 5000
PCTS = [5, 25, 50, 75, 95]


def _hist(x, bins=50):
    x = np.asarray(x, float)
    if x.size == 0 or not np.isfinite(x).any():
        return {"edges": [], "counts": []}
    lo, hi = np.nanpercentile(x, 0.5), np.nanpercentile(x, 99.5)
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    counts, edges = np.histogram(np.clip(x, lo, hi), bins=bins, range=(lo, hi))
    return {"edges": edges.tolist(), "counts": counts.tolist()}


def surface_vec(base, S, K, T, skew):
    """Vectorised version of the stylised equity surface (see marketdata.providers.simulated.surface_iv)."""
    k = np.log(K / np.asarray(S, float)) / np.sqrt(np.maximum(T, 0.01))
    return np.maximum(0.04, base * (1 - skew * k + 0.25 * skew * k * k))


def leg_sigma(l: Leg, iv_t, iv_0, S_t, S_0, T_t, T_0, surf_cfg: dict | None):
    """Implied vol of a leg on a path.
    parallel:          iv_leg(t) = iv_leg(0) + (X_t - X_0)
    sticky_moneyness:  iv_leg(t) = iv_leg(0) + surf(X_0 + dX_T, S_t, K, T_t) - surf(X_0, S_0, K, T_0)
                       with dX_T = (X_t - X_0) * (30d / max(T_t, 7d))^term_beta  (short-dated IV moves more)
    """
    base = l.iv or 0.3
    if not surf_cfg or surf_cfg.get("mode", "parallel") == "parallel":
        return np.maximum(base + (iv_t - iv_0), IV_FLOOR)
    skew = float(surf_cfg.get("skew", 0.1))
    tb = float(surf_cfg.get("term_beta", 0.0))
    dX = (iv_t - iv_0) * (30.0 / np.maximum(T_t * 365.0, 7.0)) ** tb
    s0 = surface_vec(iv_0, S_0, l.strike, T_0, skew)
    st = surface_vec(iv_0 + dX, S_t, l.strike, T_t, skew)
    return np.maximum(base + st - s0, IV_FLOOR)


def valuation_indices(dates: list[date], legs: list[Leg], n_points: int) -> list[int]:
    days = len(dates) - 1
    idx = set(np.linspace(0, days, min(n_points, days) + 1).round().astype(int).tolist())
    for l in legs:
        if l.kind == "option":
            k = max([i for i, d in enumerate(dates) if d <= l.expiration] or [0])
            idx.add(k)
    return sorted(i for i in idx if 0 <= i <= days)


def run(legs: list[Leg], sim_config: dict, today: date, r: float, model: str = "baw",
        horizon: date | None = None, n_paths: int = 1000, capital: float = 100000.0,
        valuation_points: int = 30, sample_paths: int = 30, fees: float = 0.0) -> dict:
    if not legs:
        raise ValueError("no legs to simulate")
    exps = [l.expiration for l in legs if l.kind == "option"]
    horizon = horizon or (min(exps) if exps else None)
    if horizon is None or horizon <= today:
        raise ValueError("horizon must be after today")
    days = max(trading_days_between(today, horizon), 1)
    cfg = dict(sim_config)
    cfg["days"] = days
    symbols = [a["symbol"] for a in cfg["assets"]]
    for l in legs:
        if l.symbol not in symbols:
            raise ValueError(f"leg underlying {l.symbol} missing from simulation assets")
    a_idx = [symbols.index(l.symbol) for l in legs]
    q_by = {a["symbol"]: a.get("div", 0.0) for a in cfg["assets"]}
    cost0 = entry_cost(legs)
    n_paths = int(n_paths)
    probe = simulate(cfg, [0], today)
    dates = probe["dates"]
    vidx = valuation_indices(dates, legs, valuation_points)
    vdates = [dates[i] for i in vidx]
    # cumulative cash dividends per asset by day (stock legs receive them; price drops in the path)
    div_cum = {sym: np.zeros(len(dates)) for sym in symbols}
    for sym, evs in (probe.get("dividends") or {}).items():
        for e in evs:
            div_cum[sym][e["day"]:] += e["amount"]
    exp_idx = []
    for l in legs:
        if l.kind == "option":
            exp_idx.append(max([i for i, d in enumerate(dates) if d <= l.expiration] or [0]))
        else:
            exp_idx.append(None)

    final_pnl = np.empty(n_paths)
    leg_pnl = np.empty((n_paths, len(legs)))
    final_spot = np.empty((n_paths, len(symbols)))
    pnl_series = np.empty((n_paths, len(vidx)), np.float32)
    spot_series_p = np.empty((n_paths, len(vidx), len(symbols)), np.float32)
    max_dd = np.empty(n_paths)
    samples = []
    for b0 in range(0, n_paths, BATCH):
        ids = list(range(b0, min(b0 + BATCH, n_paths)))
        res = simulate(cfg, ids, today)
        spot, iv, iv0 = res["spot"], res["iv"], res["iv0"]
        nb = len(ids)
        locked = [None] * len(legs)
        vals_by_leg = np.zeros((nb, len(vidx), len(legs)))
        for j, t in enumerate(vidx):
            d = dates[t]
            for li, l in enumerate(legs):
                S = spot[:, t, a_idx[li]]
                if l.kind == "stock":
                    vals_by_leg[:, j, li] = S + div_cum[l.symbol][t]
                    continue
                if exp_idx[li] is not None and t >= exp_idx[li]:
                    if locked[li] is None:
                        Se = spot[:, exp_idx[li], a_idx[li]]
                        locked[li] = np.maximum(Se - l.strike, 0) if l.is_call else np.maximum(l.strike - Se, 0)
                    vals_by_leg[:, j, li] = locked[li]
                    continue
                T = max((l.expiration - d).days, 0) / 365.0
                T0 = max((l.expiration - today).days, 0) / 365.0
                sig = leg_sigma(l, iv[:, t, a_idx[li]], iv0[a_idx[li]], S, spot[:, 0, a_idx[li]], T, T0,
                                cfg.get("iv_surface"))
                vals_by_leg[:, j, li] = engine.price(model, S, l.strike, T, r, q_by[l.symbol], sig, l.is_call)
        units = np.array([l.units for l in legs])
        entry = np.array([l.entry_price for l in legs])
        pnl_legs = (vals_by_leg - entry[None, None, :]) * units[None, None, :]
        pnl = pnl_legs.sum(axis=2) - fees
        sl = slice(b0, b0 + nb)
        pnl_series[sl] = pnl
        final_pnl[sl] = pnl[:, -1]
        leg_pnl[sl] = pnl_legs[:, -1, :]
        final_spot[sl] = spot[:, -1, :]
        spot_series_p[sl] = spot[:, vidx, :]
        equity = capital + np.concatenate([np.zeros((nb, 1)), pnl], axis=1)
        peak = np.maximum.accumulate(equity, axis=1)
        max_dd[sl] = ((peak - equity) / peak).max(axis=1)
        for k in range(nb):
            if len(samples) >= sample_paths:
                break
            samples.append({"path_index": ids[k],
                            "spot": {s: spot[k, :, i].round(4).tolist() for i, s in enumerate(symbols)},
                            "iv": {s: iv[k, :, i].round(4).tolist() for i, s in enumerate(symbols)},
                            "pnl": pnl[k].round(2).tolist(), "final_pnl": float(pnl[k, -1])})

    pct = {p: float(np.percentile(final_pnl, p)) for p in PCTS}
    bands_pnl = {str(p): np.percentile(pnl_series, p, axis=0).round(2).tolist() for p in PCTS}
    bands_spot = {s: {str(p): np.percentile(spot_series_p[:, :, i], p, axis=0).round(4).tolist() for p in PCTS}
                  for i, s in enumerate(symbols)}
    std_err = float(final_pnl.std(ddof=1) / math.sqrt(n_paths)) if n_paths > 1 else None
    pop = float((final_pnl > 0).mean())
    return {
        "n_paths": n_paths, "horizon": horizon.isoformat(), "trading_days": days,
        "valuation_dates": [d.isoformat() for d in vdates], "dates": [d.isoformat() for d in dates],
        "capital": capital, "entry_cost": cost0, "fees": fees,
        "stats": {
            "mean_pnl": float(final_pnl.mean()), "mean_pnl_std_error": std_err,
            "median_pnl": float(np.median(final_pnl)), "best": float(final_pnl.max()), "worst": float(final_pnl.min()),
            "probability_of_profit": pop,
            "pop_std_error": math.sqrt(pop * (1 - pop) / n_paths),
            "probability_of_loss": float((final_pnl < 0).mean()),
            "prob_loss_gt_10pct_capital": float((final_pnl < -0.10 * capital).mean()),
            "prob_loss_gt_25pct_capital": float((final_pnl < -0.25 * capital).mean()),
            "percentiles": {f"p{p}": v for p, v in pct.items()},
            "max_drawdown_mean": float(max_dd.mean()), "max_drawdown_median": float(np.median(max_dd)),
            "max_drawdown_p95": float(np.percentile(max_dd, 95)), "max_drawdown_worst": float(max_dd.max()),
            "expected_return_on_capital": float(final_pnl.mean() / capital),
        },
        "histograms": {"pnl": _hist(final_pnl), "drawdown": _hist(max_dd * 100),
                       "portfolio_value": _hist(capital + final_pnl),
                       "underlying": {s: _hist(final_spot[:, i]) for i, s in enumerate(symbols)}},
        "bands": {"pnl": bands_pnl, "spot": bands_spot},
        "leg_contribution": [{"leg": i, "description": _leg_desc(l), "mean_pnl": float(leg_pnl[:, i].mean()),
                              "std_pnl": float(leg_pnl[:, i].std()),
                              "p5": float(np.percentile(leg_pnl[:, i], 5)),
                              "p95": float(np.percentile(leg_pnl[:, i], 95))} for i, l in enumerate(legs)],
        "samples": samples,
        "final_pnl_sample": final_pnl[: min(n_paths, 2000)].round(2).tolist(),
        "disclaimer": "Simulated estimates conditional on the stated real-world regime and pricing-model "
                      "assumptions. Not a forecast or guarantee.",
    }


def _leg_desc(l: Leg) -> str:
    if l.kind == "stock":
        return f"{'Long' if l.side == 'buy' else 'Short'} {l.quantity:g} {l.symbol} shares"
    return (f"{'Long' if l.side == 'buy' else 'Short'} {l.quantity:g} {l.symbol} {l.expiration} "
            f"{l.strike:g} {l.option_type}")
