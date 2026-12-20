"""Account-level margin modes.

reg_t_strategy  Reg-T strategy-based requirement computed per strategy (default; most conservative
                because positions in different strategies cannot cover each other).
reg_t_pooled    Reg-T rules applied to ALL positions of an underlying together, so shares or long
                options held in one strategy can cover short options in another.
portfolio       Portfolio-margin approximation in the style of the CBOE/OCC TIMS risk arrays:
                every position on an underlying is revalued at 10 equally spaced price moves
                (broad-based index ETFs -8%..+6%, everything else -15%..+15%), optionally with
                implied-vol shifts; the requirement is the largest cash loss, with a minimum of
                $37.50 per option contract. Stock is fully paid in this application, so long-stock
                gains offset option losses but long-stock losses do not require additional cash.
                This is an approximation: real portfolio margin also uses house surcharges,
                concentration add-ons and offsets between correlated classes.
"""
from __future__ import annotations

from datetime import date

import numpy as np

from ..strategy.legs import Leg, strategy_value
from ..strategy.margin import strategy_requirement

MODES = ("reg_t_strategy", "reg_t_pooled", "portfolio")
BROAD_BASED = {"SPY", "QQQ", "IWM", "DIA", "VOO", "IVV", "VTI", "MDY", "OEF", "XSP", "SPX", "NDX", "RUT"}
MIN_PER_CONTRACT = 37.50


def pm_moves(symbol: str) -> np.ndarray:
    if symbol.upper() in BROAD_BASED:
        return np.linspace(-0.08, 0.06, 10)
    return np.linspace(-0.15, 0.15, 10)


def pm_group_requirement(symbol: str, legs: list[Leg], S: float, today: date, r: float, q: float, model: str,
                         iv_shifts=(0.0,)) -> dict:
    """legs carry current marks in entry_price and current IV in iv."""
    opts = [l for l in legs if l.kind == "option"]
    long_stock = [l for l in legs if l.kind == "stock" and l.side == "buy"]
    short_stock = [l for l in legs if l.kind == "stock" and l.side == "sell"]
    has_short = any(l.side == "sell" for l in opts) or bool(short_stock)
    moves = pm_moves(symbol)
    rows = []
    worst = 0.0
    for dv in iv_shifts:
        v0_opt = float(strategy_value(opts, [S], today, r, q, model, 0.0)[0]) if opts else 0.0
        for m in moves:
            Sx = S * (1 + m)
            d_opt = (float(strategy_value(opts, [Sx], today, r, q, model, dv)[0]) - v0_opt) if opts else 0.0
            d_long = sum(l.quantity * (Sx - S) for l in long_stock)
            d_short = -sum(l.quantity * (Sx - S) for l in short_stock)
            cash_pnl = d_opt + max(d_long, 0.0) + d_short
            rows.append({"move": float(m), "iv_shift": dv, "pnl": cash_pnl})
            worst = min(worst, cash_pnl)
    contracts = sum(l.quantity for l in opts)
    req = max(-worst, MIN_PER_CONTRACT * contracts) if has_short else 0.0
    return {"symbol": symbol, "requirement": float(req), "worst_scenario_loss": float(worst),
            "range": [float(moves[0]), float(moves[-1])], "scenarios": rows, "has_short_exposure": has_short}


def account_requirement(mode: str, groups: dict[str, dict], today: date, r: float, model: str,
                        short_put_mode: str = "cash_secured") -> dict:
    """groups: {symbol: {"S": spot, "q": div yield, "strategies": [[Leg,...], ...]}} with legs marked."""
    if mode not in MODES:
        raise ValueError(f"margin mode must be one of {MODES}")
    by = {}
    total = 0.0
    for sym, g in groups.items():
        S, q = g["S"], g["q"]
        if mode == "reg_t_strategy":
            req = sum(strategy_requirement(legs, S, [l.entry_price for l in legs], short_put_mode)["requirement"]
                      for legs in g["strategies"] if legs)
            detail = None
        else:
            pooled = [l for legs in g["strategies"] for l in legs]
            if not pooled:
                continue
            if mode == "reg_t_pooled":
                req = strategy_requirement(pooled, S, [l.entry_price for l in pooled], short_put_mode)["requirement"]
                detail = None
            else:
                d = pm_group_requirement(sym, pooled, S, today, r, q, model)
                req, detail = d["requirement"], d
        by[sym] = {"requirement": float(req), "detail": detail}
        total += req
    return {"mode": mode, "total": float(total), "by_underlying": by}
