"""Request schemas."""
from __future__ import annotations

import datetime as _dt
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..strategy.legs import Leg


class LegIn(BaseModel):
    kind: Literal["option", "stock"] = "option"
    option_type: Literal["call", "put"] | None = "call"
    side: Literal["buy", "sell"] = "buy"
    quantity: float = Field(1, gt=0)
    strike: float | None = None
    expiration: date | None = None
    entry_price: float | None = None
    iv: float | None = None
    multiplier: float | None = None
    symbol: str = ""
    contract_symbol: str | None = None

    def to_leg(self, symbol: str | None = None) -> Leg:
        d = self.model_dump()
        if symbol:
            d["symbol"] = symbol.upper()
        d["symbol"] = (d["symbol"] or "").upper()
        if d["entry_price"] is None:
            d["entry_price"] = 0.0
        if d["multiplier"] is None:
            d["multiplier"] = 100.0
        if d["kind"] == "stock":
            d["option_type"] = None
        return Leg.from_dict(d)


class StrategyIn(BaseModel):
    symbol: str
    legs: list[LegIn]
    account_id: int | None = None
    price_basis: Literal["natural", "mid", "given"] = "natural"
    pop_sigma: float | None = None
    pop_mu: float | None = None


class BuildIn(BaseModel):
    template_id: str
    symbol: str
    expirations: list[date]
    width: float | None = None
    distance: float | None = None
    quantity: float = 1
    account_id: int | None = None
    price_basis: Literal["natural", "mid"] = "natural"


class ScenarioIn(StrategyIn):
    moves: list[float] | None = None
    horizons: list[dict] | None = None
    iv_shift: float = 0.0
    curve_dates: list[date] | None = None
    combos: list[list[float]] | None = None
    combo_horizon: date | None = None
    price_range: float = 0.35


class OrderIn(BaseModel):
    symbol: str
    legs: list[LegIn]
    name: str | None = None
    template_id: str | None = None
    acknowledge_unlimited: bool = False
    override: bool = False
    strategy_id: int | None = None
    journal: dict | None = None


class AccountIn(BaseModel):
    name: str
    starting_capital: float = Field(100000, gt=0)
    settings: dict | None = None


class AccountPatch(BaseModel):
    name: str | None = None
    settings: dict | None = None


class CloseIn(BaseModel):
    quantity: float | None = None


class RollIn(BaseModel):
    expiration: date
    strike: float | None = None
    quantity: float | None = None
    acknowledge_unlimited: bool = False


class JournalIn(BaseModel):
    strategy_id: int | None = None
    reason: str = ""
    market_expectation: str = ""
    expected_holding_period: str = ""
    expected_profit: float | None = None
    max_acceptable_loss: float | None = None
    actual_result: str = ""
    lessons: str = ""


class AssetIn(BaseModel):
    symbol: str
    spot: float | None = None
    iv0: float | None = None
    base_vol: float | None = None
    div: float | None = None


class RegimeIn(BaseModel):
    preset: str = "gradual_bull"
    segments: list[dict] | None = None
    shocks: list[dict] | None = None
    iv_dynamics: dict | None = None
    model: Literal["gbm", "heston", "regime_switching"] = "gbm"
    heston: dict | None = None
    markov: dict | None = None
    correlation: Any = 0.7


class MonteCarloIn(BaseModel):
    symbol: str | None = None
    legs: list[LegIn] | None = None
    account_id: int | None = None
    assets: list[AssetIn] | None = None
    regime: RegimeIn = RegimeIn()
    n_paths: int = Field(1000, ge=10, le=50000)
    seed: int = 42
    horizon: date | None = None
    capital: float | None = None
    valuation_points: int = Field(30, ge=2, le=120)
    price_basis: Literal["natural", "mid", "given"] = "natural"
    save_as: str | None = None
    discrete_dividends: bool = True
    iv_surface: dict | None = None   # {"mode": "parallel"|"sticky_moneyness", "skew": 0.1, "term_beta": 0.3}


class SessionIn(BaseModel):
    name: str = "Simulation"
    source_account_id: int | None = None
    starting_capital: float | None = 100000
    symbols: list[str] = []
    assets: list[AssetIn] | None = None
    regime: RegimeIn = RegimeIn()
    days: int = Field(63, ge=1, le=1260)
    seed: int = 42
    path_index: int = Field(0, ge=0)
    discrete_dividends: bool = True


class StepIn(BaseModel):
    n: int = Field(1, ge=1, le=1260)


class JumpIn(BaseModel):
    target: Literal["date", "expiration", "end"] = "expiration"
    date: _dt.date | None = None


class CompareCandidate(BaseModel):
    name: str | None = None
    template_id: str | None = None
    legs: list[LegIn] | None = None
    width: float | None = None
    distance: float | None = None
    quantity: float = 1


class CompareIn(BaseModel):
    symbol: str
    expirations: list[date]
    candidates: list[CompareCandidate]
    move: float = 0.10
    horizon_days: int | None = None
    volatility: float | None = None
    iv_change: float = 0.0
    capital: float = 100000
    n_paths: int = Field(2000, ge=100, le=20000)
    seed: int = 42
    regime: RegimeIn | None = None
    price_basis: Literal["natural", "mid"] = "natural"
    save_as: str | None = None


class StressIn(BaseModel):
    moves: list[float] | None = None
    iv_shifts: list[float] | None = None
    days_forward: int = 0
