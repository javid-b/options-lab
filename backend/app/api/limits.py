"""Server compute caps (set by environment variables on small hosted instances).

A request above a cap is rejected with HTTP 400 and a message saying the limit. It is never silently
reduced: a Monte Carlo result with fewer paths than requested would carry a different standard error.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException

from .. import config


def check_paths(n: int, what: str = "Monte Carlo paths"):
    cap = config.MAX_MC_PATHS
    if cap and n > cap:
        raise HTTPException(400, f"{n:,} {what} requested; this server allows at most {cap:,} "
                                 f"(OPTIONS_LAB_MAX_PATHS). Reduce the number or run locally.")


def check_period(start: date, end: date):
    cap = config.MAX_BACKTEST_YEARS
    if cap and (end - start).days > cap * 365.25 + 1:
        raise HTTPException(400, f"Backtest period is {(end - start).days / 365.25:.1f} years; this server allows "
                                 f"at most {cap} (OPTIONS_LAB_MAX_BACKTEST_YEARS). Shorten it or run locally.")


def check_combos(n: int):
    cap = config.MAX_OPTIMIZE_COMBOS
    if cap and n > cap:
        raise HTTPException(400, f"{n} parameter combinations; this server allows at most {cap} "
                                 f"(OPTIONS_LAB_MAX_OPT_COMBOS). Reduce the grid or run locally.")
