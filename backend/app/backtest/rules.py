"""Systematic strategy rules: schema, defaults, validation and templates.

A rule is plain JSON so it can be stored, edited in the UI and varied by the
optimiser. Leg strike selection methods:
  delta    {"method":"delta","target":0.25,"min":0.20,"max":0.30}   |delta| at entry
  pct_otm  {"method":"pct_otm","value":0.05}                        5% out of the money
  atm      {"method":"atm"}
  offset   {"method":"offset","from":0,"width":5}  $ away from another leg, further OTM
"""
from __future__ import annotations

import copy

DEFAULT_RULE = {
    "name": "Untitled rule",
    "symbol": "SPY",
    "legs": [],
    "hold_shares": False,       # covered call: hold 100 shares per contract for the life of the trade
    "dte": {"target": 30, "min": 20, "max": 45},
    "expiry_cycle": "monthly",  # monthly (3rd Friday) | weekly (every Friday)
    "entry": {"frequency": "daily", "weekday": 0, "every_n": 5, "max_open": 1, "cooldown_days": 0,
              "iv_min": None, "iv_max": None, "iv_rank_min": None, "iv_rank_max": None, "iv_rank_lookback": 252,
              "trend": None, "sma_days": 50},
    "exit": {"profit_target_pct": None, "stop_loss_pct": None, "max_hold_days": None, "exit_dte": None},
    "sizing": {"method": "fixed", "contracts": 1, "pct": 0.02},
    "max_exposure_pct": 0.5,
}


def _merge(base, upd):
    out = copy.deepcopy(base)
    for k, v in (upd or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def normalize_rule(rule: dict) -> dict:
    r = _merge(DEFAULT_RULE, rule)
    r["symbol"] = str(r["symbol"]).upper().strip()
    if not r["symbol"]:
        raise ValueError("rule needs an underlying symbol")
    if not r["legs"]:
        raise ValueError("rule needs at least one option leg")
    for i, l in enumerate(r["legs"]):
        if l.get("option_type") not in ("call", "put"):
            raise ValueError(f"leg {i + 1}: option_type must be call or put")
        if l.get("side") not in ("buy", "sell"):
            raise ValueError(f"leg {i + 1}: side must be buy or sell")
        l.setdefault("ratio", 1)
        if l["ratio"] <= 0:
            raise ValueError(f"leg {i + 1}: ratio must be positive")
        sel = l.setdefault("select", {"method": "atm"})
        m = sel.get("method")
        if m == "delta":
            t = float(sel.get("target", 0.25))
            if not 0 < t < 1:
                raise ValueError(f"leg {i + 1}: delta target must be between 0 and 1")
            sel.setdefault("min", max(0.0, t - 0.05))
            sel.setdefault("max", min(1.0, t + 0.05))
        elif m == "offset":
            if not isinstance(sel.get("from"), int) or not 0 <= sel["from"] < i:
                raise ValueError(f"leg {i + 1}: offset must reference an earlier leg")
            if float(sel.get("width", 0)) == 0:
                raise ValueError(f"leg {i + 1}: offset width must be non-zero")
        elif m not in ("pct_otm", "atm"):
            raise ValueError(f"leg {i + 1}: unknown strike selection {m}")
    d = r["dte"]
    if not (1 <= d["min"] <= d["target"] <= d["max"]):
        raise ValueError("DTE must satisfy 1 <= min <= target <= max")
    if r["expiry_cycle"] not in ("monthly", "weekly"):
        raise ValueError("expiry_cycle must be monthly or weekly")
    e = r["entry"]
    if e["frequency"] not in ("daily", "weekly", "monthly", "every_n"):
        raise ValueError("entry frequency must be daily, weekly, monthly or every_n")
    if e["max_open"] < 1:
        raise ValueError("max_open must be at least 1")
    if r["sizing"]["method"] not in ("fixed", "risk_pct", "capital_pct"):
        raise ValueError("sizing method must be fixed, risk_pct or capital_pct")
    if not 0 < float(r["max_exposure_pct"]) <= 10:
        raise ValueError("max_exposure_pct must be between 0 and 10 (1 = 100% of equity)")
    return r


def leg(option_type, side, select, ratio=1):
    return {"option_type": option_type, "side": side, "ratio": ratio, "select": select}


TEMPLATES = {
    "monthly_put_selling": {
        "name": "Monthly put selling (30 DTE, 0.20-0.30 delta, 50% target, 100% stop)",
        "legs": [leg("put", "sell", {"method": "delta", "target": 0.25, "min": 0.20, "max": 0.30})],
        "dte": {"target": 30, "min": 21, "max": 45},
        "exit": {"profit_target_pct": 0.5, "stop_loss_pct": 1.0},
        "sizing": {"method": "fixed", "contracts": 1},
        "max_exposure_pct": 1.0,
    },
    "long_call": {
        "name": "Long call (60 DTE, 0.50-0.70 delta, +50% / -30%)",
        "legs": [leg("call", "buy", {"method": "delta", "target": 0.60, "min": 0.50, "max": 0.70})],
        "dte": {"target": 60, "min": 45, "max": 75},
        "exit": {"profit_target_pct": 0.5, "stop_loss_pct": 0.3},
        "sizing": {"method": "fixed", "contracts": 1},
    },
    "covered_call": {
        "name": "Covered call (monthly, 0.20-0.30 delta call, hold to expiry)",
        "legs": [leg("call", "sell", {"method": "delta", "target": 0.25, "min": 0.20, "max": 0.30})],
        "hold_shares": True,
        "dte": {"target": 30, "min": 21, "max": 45},
        "exit": {},
        "max_exposure_pct": 1.0,
        "sizing": {"method": "fixed", "contracts": 1},
    },
    "bull_put_spread": {
        "name": "Bull put spread (0.25 delta short, $5 wide, 50% target, 2x stop)",
        "legs": [leg("put", "sell", {"method": "delta", "target": 0.25, "min": 0.20, "max": 0.30}),
                 leg("put", "buy", {"method": "offset", "from": 0, "width": 5})],
        "dte": {"target": 30, "min": 21, "max": 45},
        "exit": {"profit_target_pct": 0.5, "stop_loss_pct": 2.0},
        "sizing": {"method": "risk_pct", "pct": 0.02},
    },
    "iron_condor": {
        "name": "Iron condor (0.16 delta shorts, $10 wings, 50% target, 21 DTE exit)",
        "legs": [leg("put", "sell", {"method": "delta", "target": 0.16, "min": 0.10, "max": 0.22}),
                 leg("put", "buy", {"method": "offset", "from": 0, "width": 10}),
                 leg("call", "sell", {"method": "delta", "target": 0.16, "min": 0.10, "max": 0.22}),
                 leg("call", "buy", {"method": "offset", "from": 2, "width": 10})],
        "dte": {"target": 45, "min": 35, "max": 60},
        "exit": {"profit_target_pct": 0.5, "exit_dte": 21},
        "sizing": {"method": "risk_pct", "pct": 0.03},
    },
    "long_straddle": {
        "name": "Long straddle when IV rank < 25% (45 DTE, exit at 21 DTE)",
        "legs": [leg("call", "buy", {"method": "atm"}), leg("put", "buy", {"method": "atm"})],
        "dte": {"target": 45, "min": 35, "max": 60},
        "entry": {"iv_rank_max": 0.25},
        "exit": {"profit_target_pct": 0.3, "exit_dte": 21},
        "sizing": {"method": "fixed", "contracts": 1},
    },
}


def template(tid: str, symbol: str = "SPY") -> dict:
    if tid not in TEMPLATES:
        raise KeyError(f"unknown backtest template {tid}")
    return normalize_rule({**copy.deepcopy(TEMPLATES[tid]), "symbol": symbol})


def list_templates():
    return [{"id": k, **template(k)} for k in TEMPLATES]


PERIODS = [
    {"id": "2018", "name": "2018 volatility (Feb 'Volmageddon', Q4 sell-off)", "start": "2018-01-01", "end": "2018-12-31"},
    {"id": "2020", "name": "2020 COVID crash and recovery", "start": "2020-01-01", "end": "2020-12-31"},
    {"id": "2022", "name": "2022 bear market", "start": "2022-01-01", "end": "2022-12-31"},
    {"id": "2023_2024", "name": "2023-2024 bull market", "start": "2023-01-01", "end": "2024-12-31"},
    {"id": "2018_2024", "name": "Full cycle 2018-2024", "start": "2018-01-01", "end": "2024-12-31"},
]
