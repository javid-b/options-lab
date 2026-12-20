"""Portfolio-level risk limits (per account, stored in account.settings["risk_limits"]).

Each limit is a fraction of account equity (or a count). A limit set to None is
not enforced. When "enabled" is true, every order preview evaluates the limits
on the portfolio AS IT WOULD BE after the order; breaches become order
violations (overridable only with the account's constraint-override permission).
"""
from __future__ import annotations

DEFAULT_LIMITS = {
    "enabled": False,
    "max_margin_utilization": 0.80,         # collateral / equity
    "max_underlying_concentration": 0.50,   # (collateral + long premium/stock value) in one underlying / equity
    "max_loss_per_underlying_pct": 0.25,    # worst-case loss from current marks in one underlying / equity
    "max_abs_dollar_delta_pct": 2.0,        # |sum of dollar deltas| / equity
    "max_abs_vega_pct": 0.02,               # |vega $ per vol point| / equity
    "max_short_option_contracts": None,     # count of short option contracts
}

LABELS = {
    "max_margin_utilization": "Margin utilisation",
    "max_underlying_concentration": "Concentration in one underlying",
    "max_loss_per_underlying_pct": "Worst-case loss in one underlying",
    "max_abs_dollar_delta_pct": "Net dollar delta",
    "max_abs_vega_pct": "Net vega",
    "max_short_option_contracts": "Short option contracts",
}


def limits_for(settings: dict) -> dict:
    out = dict(DEFAULT_LIMITS)
    out.update((settings or {}).get("risk_limits") or {})
    return out


def evaluate(metrics: dict, limits: dict) -> list[dict]:
    """metrics: margin_utilization, max_concentration (+symbol), max_underlying_loss_pct (+symbol, unlimited),
    dollar_delta_pct, vega_pct, short_contracts."""
    rows = []

    def row(key, value, detail=""):
        lim = limits.get(key)
        breach = lim is not None and value is not None and value > lim + 1e-12
        rows.append({"key": key, "label": LABELS[key], "value": value, "limit": lim, "breach": bool(breach),
                     "detail": detail})
    row("max_margin_utilization", metrics.get("margin_utilization"))
    row("max_underlying_concentration", metrics.get("max_concentration"), metrics.get("max_concentration_symbol", ""))
    if metrics.get("unlimited_loss_symbol"):
        lim = limits.get("max_loss_per_underlying_pct")
        rows.append({"key": "max_loss_per_underlying_pct", "label": LABELS["max_loss_per_underlying_pct"],
                     "value": None, "limit": lim, "breach": lim is not None,
                     "detail": f"UNLIMITED loss in {metrics['unlimited_loss_symbol']}"})
    else:
        row("max_loss_per_underlying_pct", metrics.get("max_underlying_loss_pct"), metrics.get("max_loss_symbol", ""))
    row("max_abs_dollar_delta_pct", metrics.get("dollar_delta_pct"))
    row("max_abs_vega_pct", metrics.get("vega_pct"))
    row("max_short_option_contracts", metrics.get("short_contracts"))
    return rows
