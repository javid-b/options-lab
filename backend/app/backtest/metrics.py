"""Performance statistics for backtests (pure functions, tested against hand calculations)."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date

import numpy as np


def daily_returns(equity: np.ndarray) -> np.ndarray:
    e = np.asarray(equity, float)
    return e[1:] / e[:-1] - 1.0


def drawdown_series(equity: np.ndarray) -> np.ndarray:
    e = np.asarray(equity, float)
    peak = np.maximum.accumulate(e)
    return e / peak - 1.0


def max_drawdown_duration(equity: np.ndarray) -> int:
    """Longest run of consecutive days below a previous peak."""
    dd = drawdown_series(equity)
    best = cur = 0
    for v in dd:
        cur = cur + 1 if v < 0 else 0
        best = max(best, cur)
    return best


def sharpe(r: np.ndarray, rf_annual: float = 0.0) -> float | None:
    if len(r) < 2:
        return None
    ex = r - rf_annual / 252.0
    sd = ex.std(ddof=1)
    # Undefined for (near) zero-variance series, e.g. a period with no trades earning only interest
    return float(ex.mean() / sd * math.sqrt(252)) if sd > 1e-6 else None


def sortino(r: np.ndarray, rf_annual: float = 0.0) -> float | None:
    if len(r) < 2:
        return None
    ex = r - rf_annual / 252.0
    dd = math.sqrt(float(np.mean(np.minimum(ex, 0.0) ** 2)))
    if r.std(ddof=1) <= 1e-6:
        return None
    return float(ex.mean() / dd * math.sqrt(252)) if dd > 1e-9 else None


def cagr(start_value: float, end_value: float, start: date, end: date) -> float | None:
    days = (end - start).days
    if days <= 0 or start_value <= 0 or end_value <= 0:
        return None
    return (end_value / start_value) ** (365.25 / days) - 1.0


def trade_stats(pnls: list[float], holding_days: list[int]) -> dict:
    p = np.asarray(pnls, float)
    wins, losses = p[p > 0], p[p < 0]
    gross_win, gross_loss = float(wins.sum()), float(-losses.sum())
    return {
        "trades": int(len(p)),
        "win_rate": float(len(wins) / len(p)) if len(p) else None,
        "avg_win": float(wins.mean()) if len(wins) else None,
        "avg_loss": float(losses.mean()) if len(losses) else None,
        "largest_win": float(wins.max()) if len(wins) else None,
        "largest_loss": float(losses.min()) if len(losses) else None,
        "profit_factor": (gross_win / gross_loss) if gross_loss > 0 else None,
        "expectancy": float(p.mean()) if len(p) else None,
        "avg_holding_days": float(np.mean(holding_days)) if holding_days else None,
    }


def monthly_returns(dates: list[date], equity: np.ndarray, start_value: float) -> dict:
    """{year: {month: return}} from month-end equity (first month vs starting value)."""
    out: dict = defaultdict(dict)
    prev = start_value
    for i, d in enumerate(dates):
        last_of_month = i == len(dates) - 1 or dates[i + 1].month != d.month
        if last_of_month:
            out[d.year][d.month] = float(equity[i] / prev - 1.0)
            prev = equity[i]
    return {y: m for y, m in out.items()}


def histogram(x, bins=30):
    x = np.asarray(x, float)
    if x.size == 0:
        return {"edges": [], "counts": []}
    lo, hi = float(x.min()), float(x.max())
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    c, e = np.histogram(x, bins=bins, range=(lo, hi))
    return {"edges": e.tolist(), "counts": c.tolist()}


def summarize(dates: list[date], equity: np.ndarray, capital: float, rf: float, trades: list[dict],
              capital_used: np.ndarray, in_market: np.ndarray) -> dict:
    eq = np.asarray(equity, float)
    series = np.concatenate([[capital], eq])
    r = daily_returns(series)
    dd = drawdown_series(series)
    total_pnl = float(eq[-1] - capital)
    used = capital_used[in_market] if in_market.any() else np.array([])
    avg_used = float(used.mean()) if used.size else None
    ts = trade_stats([t["pnl"] for t in trades], [t["holding_days"] for t in trades])
    return {
        "start_value": capital, "end_value": float(eq[-1]), "total_pnl": total_pnl,
        "total_return": float(eq[-1] / capital - 1.0),
        "annualized_return": cagr(capital, float(eq[-1]), dates[0], dates[-1]),
        "annualized_volatility": float(r.std(ddof=1) * math.sqrt(252)) if len(r) > 1 else None,
        "sharpe": sharpe(r, rf), "sortino": sortino(r, rf),
        "max_drawdown": float(dd.min()), "max_drawdown_duration_days": max_drawdown_duration(series),
        "capital_utilization": float(np.mean(capital_used / np.maximum(eq, 1e-9))),
        "avg_capital_in_use": avg_used,
        "return_on_capital": (total_pnl / avg_used) if avg_used else None,
        "time_in_market": float(in_market.mean()),
        **ts,
    }
