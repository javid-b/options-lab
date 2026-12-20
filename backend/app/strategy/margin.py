"""Strategy-based collateral / margin requirements (Reg-T style, per CBOE Margin Manual).

Accounting convention used by the virtual account
-------------------------------------------------
* Premiums move cash immediately: buying debits cash, selling credits cash.
* Long options and long stock are paid in full (no stock margin leverage).
* The *requirement* computed here is cash that must be held in reserve for
  short option exposure. Buying power = cash - total requirement.

Rules
-----
covered call         short call covered by 100 long shares per contract -> 0
call spread          short call paired with long call expiring same day or later
                     -> max(0, K_long - K_short) x multiplier
put spread           short put paired with long put expiring same day or later
                     -> max(0, K_short - K_long) x multiplier
cash-secured put     K x multiplier (default mode)
naked put (Reg-T)    (max(20% S - OTM, 10% K) + option value) x multiplier
naked call (Reg-T)   (max(20% S - OTM, 10% S) + option value) x multiplier
Single-expiration strategies are additionally capped at their worst-case
expiration cash outflow (e.g. an iron condor only needs the wider wing),
which matches the CBOE treatment of iron condors / butterflies.

Limitations (documented, Phase 5): no portfolio margin, no cross-strategy
covering (shares in a different strategy do not cover a short call), short stock
uses the 150% Reg-T initial requirement, no house surcharges, no concentration rules.
"""
from __future__ import annotations

from .analytics import asymptotic_slope, is_single_expiry, option_legs
from .legs import Leg


def naked_call_requirement(S, K, option_price, contracts, multiplier=100.0):
    otm = max(K - S, 0.0)
    return (max(0.20 * S - otm, 0.10 * S) + option_price) * contracts * multiplier


def naked_put_requirement(S, K, option_price, contracts, multiplier=100.0):
    otm = max(S - K, 0.0)
    return (max(0.20 * S - otm, 0.10 * K) + option_price) * contracts * multiplier


def _expiry_cash_floor(legs: list[Leg]) -> float | None:
    """Worst-case cash outflow at a common expiration (premiums excluded)."""
    if not option_legs(legs) or not is_single_expiry(legs) or asymptotic_slope(legs) < -1e-9:
        return None
    knots = [0.0] + sorted({float(l.strike) for l in option_legs(legs)})
    worst = 0.0
    for S in knots:
        v = 0.0
        for l in legs:
            if l.kind == "stock":
                v += l.units * S
            elif l.is_call:
                v += l.units * max(S - l.strike, 0.0)
            else:
                v += l.units * max(l.strike - S, 0.0)
        worst = min(worst, v)
    return -worst


def strategy_requirement(legs: list[Leg], S: float, option_prices: list[float] | None = None,
                         short_put_mode: str = "cash_secured") -> dict:
    """Collateral to reserve for a strategy. ``option_prices`` = current per-share value of each leg."""
    if option_prices is None:
        option_prices = [l.entry_price for l in legs]
    items = []
    req = 0.0
    naked_calls = False
    shares = sum(l.quantity for l in legs if l.kind == "stock" and l.side == "buy")
    longs = {"call": [], "put": []}
    shorts = []
    for i, l in enumerate(legs):
        if l.kind != "option":
            continue
        if l.side == "buy":
            longs[l.option_type].append([i, l, l.quantity])
        else:
            shorts.append([i, l, l.quantity])
    # Pair calls first: cheapest cover = lowest strike long call; puts: highest strike.
    longs["call"].sort(key=lambda x: x[1].strike)
    longs["put"].sort(key=lambda x: -x[1].strike)
    shorts.sort(key=lambda x: (x[1].option_type, x[1].expiration))
    for si, sl, sq in shorts:
        remaining = sq
        if sl.is_call and shares > 0:
            cover = min(remaining, shares // sl.multiplier if sl.multiplier else 0)
            if cover > 0:
                shares -= cover * sl.multiplier
                remaining -= cover
                items.append({"leg": si, "type": "covered_call", "contracts": cover, "requirement": 0.0})
        for entry in longs[sl.option_type]:
            if remaining <= 0:
                break
            li, ll, lq = entry
            if lq <= 0 or ll.expiration < sl.expiration or ll.multiplier != sl.multiplier:
                continue
            n = min(remaining, lq)
            width = (ll.strike - sl.strike) if sl.is_call else (sl.strike - ll.strike)
            amt = max(0.0, width) * n * sl.multiplier
            req += amt
            entry[2] -= n
            remaining -= n
            items.append({"leg": si, "paired_with": li, "type": f"{sl.option_type}_spread",
                          "contracts": n, "requirement": amt})
        if remaining > 0:
            px = option_prices[si]
            if sl.is_call:
                amt = naked_call_requirement(S, sl.strike, px, remaining, sl.multiplier)
                naked_calls = True
                items.append({"leg": si, "type": "naked_call", "contracts": remaining, "requirement": amt})
            elif short_put_mode == "cash_secured":
                amt = sl.strike * remaining * sl.multiplier
                items.append({"leg": si, "type": "cash_secured_put", "contracts": remaining, "requirement": amt})
            else:
                amt = naked_put_requirement(S, sl.strike, px, remaining, sl.multiplier)
                items.append({"leg": si, "type": "naked_put", "contracts": remaining, "requirement": amt})
            req += amt
    for i, l in enumerate(legs):
        if l.kind == "stock" and l.side == "sell":
            amt = 1.5 * S * l.quantity  # Reg-T initial: proceeds (credited to cash) + 50%
            req += amt
            items.append({"leg": i, "type": "short_stock", "shares": l.quantity, "requirement": amt})
    floor = _expiry_cash_floor(legs)
    method = "pairing"
    if floor is not None and floor < req:
        # Cash-secured mode must not be undercut by the cap for naked short puts
        req = floor
        method = "expiration_worst_case"
    return {"requirement": float(req), "method": method, "items": items,
            "naked_calls": naked_calls, "short_put_mode": short_put_mode}
