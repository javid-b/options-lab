"""Predefined strategy templates.

A template is a list of relative leg specs. ``build`` turns it into concrete
legs using either listed strikes (from an options chain) or a standard strike
grid. Every generated leg stays fully editable afterwards.

Relative strike notation
    ("atm", n)  ATM strike shifted by n x width
    ("otm", n)  for calls: spot + distance + n x width; for puts: spot - distance - n x width
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from .legs import Leg


@dataclass(frozen=True)
class LegSpec:
    kind: str           # option | stock
    option_type: str | None
    side: str
    ratio: float
    anchor: str = "atm"  # atm | otm
    steps: float = 0.0   # width multiples
    expiry: int = 0      # 0 = near, 1 = far


def C(side, anchor="atm", steps=0, ratio=1, expiry=0):
    return LegSpec("option", "call", side, ratio, anchor, steps, expiry)


def P(side, anchor="atm", steps=0, ratio=1, expiry=0):
    return LegSpec("option", "put", side, ratio, anchor, steps, expiry)


def STOCK(side="buy", shares=100):
    return LegSpec("stock", None, side, shares)


TEMPLATES: dict[str, dict] = {
    # Directional
    "long_call":        {"name": "Long Call", "group": "Directional", "legs": [C("buy")]},
    "long_put":         {"name": "Long Put", "group": "Directional", "legs": [P("buy")]},
    "short_call":       {"name": "Short Call (naked)", "group": "Directional", "legs": [C("sell", "otm")]},
    "short_put":        {"name": "Short Put", "group": "Directional", "legs": [P("sell", "otm")]},
    "bull_call_spread": {"name": "Bull Call Spread", "group": "Directional", "legs": [C("buy"), C("sell", "atm", 1)]},
    "bear_put_spread":  {"name": "Bear Put Spread", "group": "Directional", "legs": [P("buy"), P("sell", "atm", -1)]},
    "bull_put_spread":  {"name": "Bull Put Spread", "group": "Directional", "legs": [P("sell", "otm"), P("buy", "otm", 1)]},
    "bear_call_spread": {"name": "Bear Call Spread", "group": "Directional", "legs": [C("sell", "otm"), C("buy", "otm", 1)]},
    "long_stock":       {"name": "Long Stock (100 shares)", "group": "Directional", "legs": [STOCK()]},
    "synthetic_long":   {"name": "Synthetic Long Stock", "group": "Directional", "legs": [C("buy"), P("sell")]},
    "synthetic_short":  {"name": "Synthetic Short Stock", "group": "Directional", "legs": [C("sell"), P("buy")]},
    # Volatility
    "long_straddle":    {"name": "Long Straddle", "group": "Volatility", "legs": [C("buy"), P("buy")]},
    "short_straddle":   {"name": "Short Straddle", "group": "Volatility", "legs": [C("sell"), P("sell")]},
    "long_strangle":    {"name": "Long Strangle", "group": "Volatility", "legs": [C("buy", "otm"), P("buy", "otm")]},
    "short_strangle":   {"name": "Short Strangle", "group": "Volatility", "legs": [C("sell", "otm"), P("sell", "otm")]},
    "iron_condor":      {"name": "Iron Condor", "group": "Volatility",
                         "legs": [P("buy", "otm", 1), P("sell", "otm"), C("sell", "otm"), C("buy", "otm", 1)]},
    "iron_butterfly":   {"name": "Iron Butterfly", "group": "Volatility",
                         "legs": [P("buy", "atm", -1), P("sell"), C("sell"), C("buy", "atm", 1)]},
    # Advanced
    "call_calendar":    {"name": "Call Calendar Spread", "group": "Advanced", "legs": [C("sell"), C("buy", expiry=1)]},
    "put_calendar":     {"name": "Put Calendar Spread", "group": "Advanced", "legs": [P("sell"), P("buy", expiry=1)]},
    "call_diagonal":    {"name": "Call Diagonal Spread", "group": "Advanced", "legs": [C("sell", "otm"), C("buy", expiry=1)]},
    "put_diagonal":     {"name": "Put Diagonal Spread", "group": "Advanced", "legs": [P("sell", "otm"), P("buy", expiry=1)]},
    "call_ratio_spread": {"name": "Call Ratio Spread (1x2)", "group": "Advanced",
                          "legs": [C("buy"), C("sell", "atm", 1, ratio=2)]},
    "put_ratio_spread": {"name": "Put Ratio Spread (1x2)", "group": "Advanced",
                         "legs": [P("buy"), P("sell", "atm", -1, ratio=2)]},
    "call_butterfly":   {"name": "Long Call Butterfly", "group": "Advanced",
                         "legs": [C("buy", "atm", -1), C("sell", ratio=2), C("buy", "atm", 1)]},
    "put_butterfly":    {"name": "Long Put Butterfly", "group": "Advanced",
                         "legs": [P("buy", "atm", 1), P("sell", ratio=2), P("buy", "atm", -1)]},
    "jade_lizard":      {"name": "Jade Lizard", "group": "Advanced",
                         "legs": [P("sell", "otm"), C("sell", "otm"), C("buy", "otm", 1)]},
    "covered_call":     {"name": "Covered Call", "group": "Advanced", "legs": [STOCK(), C("sell", "otm")]},
    "cash_secured_put": {"name": "Cash-Secured Put", "group": "Advanced", "legs": [P("sell", "otm")]},
    "protective_put":   {"name": "Protective Put", "group": "Advanced", "legs": [STOCK(), P("buy", "otm")]},
    "collar":           {"name": "Collar", "group": "Advanced", "legs": [STOCK(), P("buy", "otm"), C("sell", "otm")]},
}


def standard_strike_step(price: float) -> float:
    if price < 25:
        return 0.5
    if price < 200:
        return 1.0
    if price < 1000:
        return 5.0
    return 10.0


def build(template_id: str, spot: float, expirations: list[date], symbol: str = "",
          width: float | None = None, distance: float | None = None, quantity: float = 1,
          strikes_for: Callable[[date], list[float]] | None = None) -> list[Leg]:
    """Instantiate a template.

    width     strike spacing between wings (default: ~2.5% of spot, snapped)
    distance  OTM distance for short/OTM legs (default: ~5% of spot)
    strikes_for(expiration) -> listed strikes; if omitted a standard grid is used.
    """
    if template_id not in TEMPLATES:
        raise KeyError(f"unknown template {template_id}")
    if not expirations:
        raise ValueError("at least one expiration required")
    step = standard_strike_step(spot)
    width = width or max(step, round(spot * 0.025 / step) * step)
    distance = distance if distance is not None else max(step, round(spot * 0.05 / step) * step)
    exps = sorted(expirations)
    legs: list[Leg] = []
    for spec in TEMPLATES[template_id]["legs"]:
        if spec.kind == "stock":
            legs.append(Leg(kind="stock", side=spec.side, quantity=spec.ratio * quantity,
                            entry_price=spot, symbol=symbol))
            continue
        exp = exps[min(spec.expiry, len(exps) - 1)]
        if spec.anchor == "atm":
            target = spot + spec.steps * width
        else:
            if spec.option_type == "call":
                target = spot + distance + spec.steps * width
            else:
                target = spot - distance - spec.steps * width
        listed = sorted(strikes_for(exp)) if strikes_for else None
        strike = _snap(target, listed, step, spot)
        legs.append(Leg(kind="option", option_type=spec.option_type, side=spec.side,
                        quantity=spec.ratio * quantity, strike=strike, expiration=exp, symbol=symbol,
                        meta={"target": target}))
    _separate_collisions(legs, spot, listed_fn=strikes_for, step=step)
    return legs


def _snap(target, listed, step, spot):
    """Nearest strike; ties are broken away from spot (more OTM)."""
    away = 1 if target >= spot else -1
    if listed:
        return min(listed, key=lambda k: (round(abs(k - target), 9), -away * k))
    return max(step, round(target / step) * step)


def _separate_collisions(legs, spot, listed_fn, step):
    """If snapping collapsed two strikes that the template intends to differ,
    push the OUTER leg (target further from spot) one listed strike outward."""
    opts = [l for l in legs if l.kind == "option"]
    for _ in range(4):
        moved = False
        for i, li in enumerate(opts):
            for lj in opts[:i]:
                ti, tj = li.meta.get("target"), lj.meta.get("target")
                if (li.option_type == lj.option_type and li.expiration == lj.expiration
                        and li.strike == lj.strike and ti is not None and abs(ti - tj) > 1e-9):
                    outer = li if abs(ti - spot) >= abs(tj - spot) else lj
                    to = outer.meta["target"]
                    other_t = tj if outer is li else ti
                    direction = 1 if to > other_t else -1
                    listed = sorted(listed_fn(outer.expiration)) if listed_fn else None
                    if listed:
                        idx = listed.index(outer.strike)
                        outer.strike = listed[min(max(idx + direction, 0), len(listed) - 1)]
                    else:
                        outer.strike = max(step, outer.strike + direction * step)
                    moved = True
        if not moved:
            break


def list_templates():
    return [{"id": k, "name": v["name"], "group": v["group"],
             "legs": [{"kind": s.kind, "option_type": s.option_type, "side": s.side, "ratio": s.ratio,
                       "anchor": s.anchor, "steps": s.steps, "expiry": s.expiry} for s in v["legs"]],
             "needs_two_expirations": any(s.expiry == 1 for s in v["legs"])}
            for k, v in TEMPLATES.items()]
