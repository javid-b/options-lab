"""Strategy leg representation and valuation helpers."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Iterable

import numpy as np

from ..pricing import engine

IV_FLOOR = 0.01
DEFAULT_MULTIPLIER = 100.0


@dataclass
class Leg:
    kind: str = "option"            # "option" | "stock"
    option_type: str | None = "call"  # "call" | "put" (options only)
    side: str = "buy"               # "buy" | "sell"
    quantity: float = 1.0           # contracts (options) or shares (stock); always positive
    strike: float | None = None
    expiration: date | None = None
    entry_price: float = 0.0        # premium per share (options) or price per share (stock)
    iv: float | None = None         # implied vol used for theoretical valuation
    multiplier: float = DEFAULT_MULTIPLIER  # 100 for standard contracts; adjusted contracts differ
    symbol: str = ""
    contract_symbol: str | None = None
    meta: dict = field(default_factory=dict)

    def __post_init__(self):
        if isinstance(self.expiration, str):
            self.expiration = date.fromisoformat(self.expiration[:10])
        if self.kind == "stock":
            self.multiplier = 1.0
            self.option_type = None
        if self.side not in ("buy", "sell"):
            raise ValueError("side must be 'buy' or 'sell'")
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        if self.kind == "option":
            if self.option_type not in ("call", "put"):
                raise ValueError("option_type must be 'call' or 'put'")
            if self.strike is None or self.strike <= 0 or self.expiration is None:
                raise ValueError("option legs need a positive strike and an expiration")

    @property
    def sign(self) -> int:
        return 1 if self.side == "buy" else -1

    @property
    def units(self) -> float:
        """Signed share-equivalent exposure: +100 for one long contract."""
        return self.sign * self.quantity * self.multiplier

    @property
    def is_call(self) -> bool:
        return self.option_type == "call"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["expiration"] = self.expiration.isoformat() if self.expiration else None
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Leg":
        keys = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in keys})


def year_fraction(start: date, end: date) -> float:
    """Calendar-day ACT/365 year fraction, floored at zero."""
    return max((end - start).days, 0) / 365.0


def leg_price(leg: Leg, S, val_date: date, r: float, q: float, model: str = "baw",
              iv_shift: float = 0.0, iv_override: float | None = None):
    """Per-share theoretical value of one leg for underlying price(s) S at val_date.

    Options at/after expiration are worth intrinsic value. ``iv_shift`` is an
    additive change in implied vol expressed in decimal (0.10 = +10 vol points).
    """
    S = np.asarray(S, dtype=float)
    if leg.kind == "stock":
        return S.copy()
    T = year_fraction(val_date, leg.expiration)
    if T <= 0:
        return np.maximum(S - leg.strike, 0.0) if leg.is_call else np.maximum(leg.strike - S, 0.0)
    base_iv = iv_override if iv_override is not None else (leg.iv if leg.iv else 0.30)
    sigma = np.maximum(base_iv + iv_shift, IV_FLOOR)
    return engine.price(model, S, leg.strike, T, r, q, sigma, leg.is_call)


def strategy_value(legs: Iterable[Leg], S, val_date: date, r: float, q: float,
                   model: str = "baw", iv_shift: float = 0.0):
    """Total signed dollar value of all legs (long positive, short negative)."""
    S = np.asarray(S, dtype=float)
    total = np.zeros_like(S, dtype=float)
    for leg in legs:
        total = total + leg.units * leg_price(leg, S, val_date, r, q, model, iv_shift)
    return total


def entry_cost(legs: Iterable[Leg]) -> float:
    """Net dollars paid to open (positive = debit, negative = credit)."""
    return float(sum(leg.units * leg.entry_price for leg in legs))


def strategy_pnl(legs, S, val_date, r, q, model="baw", iv_shift=0.0, fees: float = 0.0):
    return strategy_value(legs, S, val_date, r, q, model, iv_shift) - entry_cost(legs) - fees


def position_greeks(legs: Iterable[Leg], S: float, val_date: date, r: float, q: float,
                    model: str = "baw", iv_shift: float = 0.0) -> dict:
    """Dollar-scaled position Greeks: sum of units * per-share Greek.

    delta is in share-equivalents (e.g. +50 = like holding 50 shares),
    theta in $/day, vega in $ per vol point, rho in $ per 1% rate, gamma in
    share-equivalents per $1 move.
    """
    out = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0, "rho": 0.0}
    for leg in legs:
        if leg.kind == "stock":
            out["delta"] += leg.units
            continue
        T = year_fraction(val_date, leg.expiration)
        if T <= 0:
            itm = S > leg.strike if leg.is_call else S < leg.strike
            out["delta"] += leg.units * ((1 if leg.is_call else -1) if itm else 0)
            continue
        sig = max((leg.iv or 0.30) + iv_shift, IV_FLOOR)
        g = engine.greeks(model, S, leg.strike, T, r, q, sig, leg.is_call)
        for k in out:
            out[k] += leg.units * float(g[k])
    return out
