"""Parameter optimisation with out-of-sample and walk-forward validation.

Grid parameters (each a list of values):
  dte_target          rule.dte.target (min/max set to target x 0.7 / x 1.5)
  delta_target        every delta-selected leg: target, band +/- 0.05
  profit_target_pct   rule.exit.profit_target_pct   (None = no target)
  stop_loss_pct       rule.exit.stop_loss_pct       (None = no stop)
  max_hold_days, exit_dte

Out-of-sample: the period is split at `is_fraction`; every combination is run
separately on the in-sample and out-of-sample windows (fresh capital each).
Ranking uses in-sample results only; out-of-sample results show how much of
the in-sample edge survives.

Walk-forward: rolling folds of `train_days` followed by `test_days` (calendar
days), stepping by `test_days`. In each fold the best combination on the
training window is selected and then run on the following, unseen test window.
The test windows are chained into one out-of-sample equity curve.
"""
from __future__ import annotations

import copy
import itertools
import math
from datetime import date, timedelta

import numpy as np

from .data import Series
from .engine import BTConfig, Backtester
from .metrics import summarize
from .rules import normalize_rule

PARAMS = ("dte_target", "delta_target", "profit_target_pct", "stop_loss_pct", "max_hold_days", "exit_dte")
OBJECTIVES = ("sharpe", "sortino", "total_return", "annualized_return", "profit_factor", "return_over_drawdown")
MAX_COMBOS = 300


def apply_params(rule: dict, params: dict) -> dict:
    r = copy.deepcopy(rule)
    for k, v in params.items():
        if k == "dte_target":
            v = int(v)
            r["dte"] = {"target": v, "min": max(1, int(round(v * 0.7))), "max": max(v, int(round(v * 1.5)))}
        elif k == "delta_target":
            for l in r["legs"]:
                if l["select"]["method"] == "delta":
                    l["select"] = {"method": "delta", "target": float(v), "min": max(0.01, float(v) - 0.05),
                                   "max": min(0.99, float(v) + 0.05)}
        elif k in ("profit_target_pct", "stop_loss_pct", "max_hold_days", "exit_dte"):
            r["exit"][k] = v
        else:
            raise ValueError(f"unknown optimisation parameter {k}")
    return normalize_rule(r)


def combos(grid: dict) -> list[dict]:
    keys = [k for k in PARAMS if k in grid and grid[k]]
    if not keys:
        raise ValueError("grid is empty")
    out = [dict(zip(keys, vals)) for vals in itertools.product(*[grid[k] for k in keys])]
    if len(out) > MAX_COMBOS:
        raise ValueError(f"{len(out)} combinations; the limit is {MAX_COMBOS}. Reduce the grid.")
    return out


def score(m: dict, objective: str) -> float:
    if objective == "return_over_drawdown":
        dd = abs(m.get("max_drawdown") or 0)
        v = (m.get("annualized_return") or 0) / dd if dd > 1e-9 else None
    else:
        v = m.get(objective)
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return -1e18
    if m.get("trades", 0) == 0:
        return -1e18
    return float(v)


KEEP = ("total_return", "annualized_return", "sharpe", "sortino", "max_drawdown", "trades", "win_rate",
        "profit_factor", "expectancy")


def _short(res: dict) -> dict:
    m = res["metrics"]
    return {k: m.get(k) for k in KEEP}


def optimize(series: Series, rule: dict, cfg: BTConfig, grid: dict, start: date, end: date,
             objective: str = "sharpe", is_fraction: float = 0.7, top_n: int = 10) -> dict:
    if objective not in OBJECTIVES:
        raise ValueError(f"objective must be one of {OBJECTIVES}")
    if not 0.3 <= is_fraction <= 0.9:
        raise ValueError("in-sample fraction must be between 0.3 and 0.9")
    rule = normalize_rule(rule)
    split = start + timedelta(days=int((end - start).days * is_fraction))
    rows = []
    for p in combos(grid):
        r = apply_params(rule, p)
        bt = Backtester(series, r, cfg)
        ins = bt.run(start, split)
        oos = bt.run(split + timedelta(days=1), end)
        rows.append({"params": p, "in_sample": _short(ins), "out_of_sample": _short(oos),
                     "is_score": score(ins["metrics"], objective), "oos_score": score(oos["metrics"], objective)})
    rows.sort(key=lambda x: x["is_score"], reverse=True)
    for rank, r in enumerate(rows, 1):
        r["is_rank"] = rank
    oos_sorted = sorted(rows, key=lambda x: x["oos_score"], reverse=True)
    for rank, r in enumerate(oos_sorted, 1):
        r["oos_rank"] = rank
    valid = [r for r in rows if r["is_score"] > -1e17 and r["oos_score"] > -1e17]
    corr = None
    if len(valid) >= 3:
        a = np.array([r["is_score"] for r in valid])
        b = np.array([r["oos_score"] for r in valid])
        if a.std() > 0 and b.std() > 0:
            corr = float(np.corrcoef(a, b)[0, 1])
    best = rows[0]
    top = rows[:max(1, min(top_n, len(rows)))]
    top_oos = [r["oos_score"] for r in top if r["oos_score"] > -1e17]
    return {
        "objective": objective, "split_date": split.isoformat(), "start": start.isoformat(), "end": end.isoformat(),
        "n_combinations": len(rows), "results": rows,
        "best_in_sample": best,
        "diagnostics": {
            "best_is_score": best["is_score"], "best_oos_score": best["oos_score"],
            "best_oos_rank_of_is_winner": best["oos_rank"],
            "median_oos_score_top": float(np.median(top_oos)) if top_oos else None,
            "is_oos_rank_correlation_proxy": corr,
            "note": ("If the in-sample winner ranks poorly out-of-sample, or in-sample and out-of-sample scores are "
                     "uncorrelated, the 'best' parameters are probably fitted to noise."),
        },
    }


def walk_forward(series: Series, rule: dict, cfg: BTConfig, grid: dict, start: date, end: date,
                 train_days: int = 730, test_days: int = 182, objective: str = "sharpe") -> dict:
    rule = normalize_rule(rule)
    if train_days < 90 or test_days < 30:
        raise ValueError("train window must be >= 90 days and test window >= 30 days")
    folds = []
    t0 = start
    while t0 + timedelta(days=train_days + 30) <= end and len(folds) < 24:
        tr_end = t0 + timedelta(days=train_days)
        te_start = tr_end + timedelta(days=1)
        te_end = min(tr_end + timedelta(days=test_days), end)
        folds.append((t0, tr_end, te_start, te_end))
        t0 = t0 + timedelta(days=test_days)
    if not folds:
        raise ValueError("period too short for the chosen train/test windows")
    cs = combos(grid)
    out_folds = []
    chained_dates, chained_eq, base_eq = [], [], []
    level = base_level = cfg.capital
    all_trades = []
    for (a, b, c, d) in folds:
        scored = []
        for p in cs:
            res = Backtester(series, apply_params(rule, p), cfg).run(a, b)
            scored.append((score(res["metrics"], objective), p))
        scored.sort(key=lambda x: x[0], reverse=True)
        valid_train = scored[0][0] > -1e17
        best_p = scored[0][1] if valid_train else {}
        test = Backtester(series, apply_params(rule, best_p), cfg).run(c, d)
        base = Backtester(series, rule, cfg).run(c, d)
        eq = np.array(test["equity"]) / cfg.capital
        beq = np.array(base["equity"]) / cfg.capital
        chained_dates += test["dates"]
        chained_eq += list(level * eq)
        base_eq += list(base_level * beq)
        level *= eq[-1]
        base_level *= beq[-1]
        all_trades += test["trades"]
        out_folds.append({"train_start": a.isoformat(), "train_end": b.isoformat(), "test_start": c.isoformat(),
                          "test_end": d.isoformat(), "chosen_params": best_p,
                          "train_score": scored[0][0] if valid_train else None,
                          "note": None if valid_train else "no combination traded in training; base rule used",
                          "test": _short(test), "base_rule_test": _short(base)})
    dts = [date.fromisoformat(x) for x in chained_dates]
    eq = np.array(chained_eq)
    used = np.zeros(len(eq))
    rf = float(np.mean(series.rate))
    oos = summarize(dts, eq, cfg.capital, rf, all_trades, used, np.ones(len(eq), bool))
    beq = np.array(base_eq)
    base_m = summarize(dts, beq, cfg.capital, rf, [], used, np.ones(len(beq), bool))
    return {"objective": objective, "folds": out_folds, "dates": chained_dates, "equity": eq.round(2).tolist(),
            "base_rule_equity": beq.round(2).tolist(),
            "oos_metrics": {k: oos.get(k) for k in KEEP}, "base_rule_metrics": {k: base_m.get(k) for k in KEEP},
            "note": ("Each test window uses only parameters chosen on the preceding training window. Compare the "
                     "walk-forward curve with the un-optimised base rule over the same test windows.")}
