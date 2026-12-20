"""Scenario analysis: strategy value under price x time x implied-vol changes.

* Price moves are percentages of the current underlying price.
* IV changes are ADDITIVE percentage points (0.10 = +10 vol points), applied to
  every leg's implied vol.
* A horizon after a leg's expiration values that leg at intrinsic value for
  the scenario price.
All values are theoretical model prices (risk-neutral pricing model) - not
market quotes.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from .legs import Leg, entry_cost, strategy_value

DEFAULT_MOVES = [-0.30, -0.20, -0.10, -0.05, 0.0, 0.05, 0.10, 0.20, 0.30]
DEFAULT_COMBOS = [(0.10, 0.0), (0.10, 0.10), (0.10, -0.10), (-0.10, 0.0), (-0.10, 0.10), (-0.10, -0.10),
                  (0.0, 0.10), (0.0, -0.10)]


def default_horizons(today: date, legs: list[Leg]) -> list[dict]:
    exps = sorted({l.expiration for l in legs if l.kind == "option"})
    front = exps[0] if exps else today + timedelta(days=30)
    hs = [("Tomorrow", 1), ("1 week", 7), ("2 weeks", 14), ("1 month", 30), ("3 months", 91)]
    out = [{"label": lbl, "date": (today + timedelta(days=d)).isoformat()} for lbl, d in hs
           if today + timedelta(days=d) < front]
    out.append({"label": "Expiration", "date": front.isoformat()})
    return out


def scenario_grid(legs: list[Leg], S0: float, today: date, r: float, q: float, model: str = "baw",
                  moves=None, horizons=None, iv_shift: float = 0.0, capital: float | None = None,
                  fees: float = 0.0) -> dict:
    moves = moves if moves is not None else DEFAULT_MOVES
    horizons = horizons or default_horizons(today, legs)
    cost = entry_cost(legs)
    basis = capital if capital and capital > 0 else (abs(cost) if cost else None)
    rows = []
    prices = np.array([S0 * (1 + m) for m in moves])
    for h in horizons:
        d = date.fromisoformat(h["date"]) if isinstance(h["date"], str) else h["date"]
        vals = strategy_value(legs, prices, d, r, q, model, iv_shift)
        pnl = vals - cost - fees
        cells = []
        for m, p, v, pl in zip(moves, prices, vals, pnl):
            cells.append({"move": m, "price": float(p), "value": float(v), "pnl": float(pl),
                          "pct_of_premium": float(pl / abs(cost)) if cost else None,
                          "return_on_capital": float(pl / capital) if capital else None})
        rows.append({"label": h.get("label", h["date"]), "date": d.isoformat(), "cells": cells})
    return {"moves": moves, "horizons": rows, "iv_shift": iv_shift, "entry_cost": cost, "capital": capital,
            "basis": basis}


def vol_price_combos(legs: list[Leg], S0: float, today: date, r: float, q: float, model: str = "baw",
                     horizon: date | None = None, combos=None, capital: float | None = None, fees: float = 0.0):
    combos = combos or DEFAULT_COMBOS
    exps = sorted({l.expiration for l in legs if l.kind == "option"})
    horizon = horizon or (today + timedelta(days=7) if not exps else min(today + timedelta(days=7), exps[0]))
    cost = entry_cost(legs)
    out = []
    for move, dv in combos:
        v = float(strategy_value(legs, np.array([S0 * (1 + move)]), horizon, r, q, model, dv)[0])
        pnl = v - cost - fees
        out.append({"move": move, "iv_change": dv, "price": S0 * (1 + move), "value": v, "pnl": pnl,
                    "return_on_capital": pnl / capital if capital else None})
    return {"horizon": horizon.isoformat(), "rows": out}


def curves(legs: list[Leg], S0: float, today: date, r: float, q: float, model: str = "baw",
           dates: list[date] | None = None, iv_shift: float = 0.0, price_range: float = 0.35,
           points: int = 161, fees: float = 0.0) -> dict:
    """P&L vs underlying price for several valuation dates (Chart B)."""
    exps = sorted({l.expiration for l in legs if l.kind == "option"})
    front = exps[0] if exps else today + timedelta(days=30)
    if not dates:
        span = (front - today).days
        dates = sorted({today, today + timedelta(days=max(span // 3, 1)),
                        today + timedelta(days=max(2 * span // 3, 1)), front})
    strikes = [l.strike for l in legs if l.kind == "option"]
    lo, hi = S0 * (1 - price_range), S0 * (1 + price_range)
    xs = np.unique(np.concatenate([np.linspace(max(lo, 0.01), hi, points),
                                   np.array([k for k in strikes if lo < k < hi], float)]))
    cost = entry_cost(legs)
    series = []
    for d in dates:
        v = strategy_value(legs, xs, d, r, q, model, iv_shift) - cost - fees
        series.append({"date": d.isoformat(), "pnl": np.asarray(v).round(4).tolist(),
                       "days_from_today": (d - today).days})
    return {"price": xs.round(4).tolist(), "series": series, "iv_shift": iv_shift, "spot": S0}
