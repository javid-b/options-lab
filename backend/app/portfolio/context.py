"""Market contexts: where an account gets prices from.

LiveContext       paper accounts - real/delayed quotes from the market data
                  service; theoretical price with a modelled spread only when
                  no two-sided quote exists (labelled "model").
SimulationContext simulation accounts - underlying prices and implied-vol level
                  come from the active simulated path; every option price is a
                  theoretical model price with a modelled spread (labelled
                  "simulated").
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from ..pricing import engine
from ..strategy.legs import IV_FLOOR, year_fraction


@dataclass
class OptionPx:
    bid: float
    ask: float
    mid: float
    iv: float | None
    quality: str
    source: str                 # market | model
    contract_symbol: str | None = None
    multiplier: float = 100.0


def modeled_quote(theo: float, spread_pct: float, tick: float) -> tuple[float, float]:
    full = max(2 * tick, spread_pct * theo)
    half = full / 2
    bid = max(0.0, math.floor((theo - half) / tick + 1e-9) * tick)
    ask = math.ceil((theo + half) / tick - 1e-9) * tick
    return round(bid, 4), round(ask, 4)


class MarketContext:
    today: date
    r: float
    model: str
    kind: str

    def spot(self, symbol: str) -> tuple[float, str]:
        raise NotImplementedError

    def dividend_yield(self, symbol: str) -> float:
        return 0.0

    def iv_shift(self, symbol: str) -> float:
        return 0.0

    def next_dividend(self, symbol: str, after: date, until: date):
        """(ex_date, amount, status) of the next dividend in (after, until], or None."""
        return None

    def option_quote(self, symbol, option_type, strike, expiration, ref_iv=None) -> OptionPx:
        raise NotImplementedError

    def theoretical(self, symbol, option_type, strike, expiration, iv, spot=None) -> float:
        S = spot if spot is not None else self.spot(symbol)[0]
        T = year_fraction(self.today, expiration)
        if T <= 0:
            return max(S - strike, 0.0) if option_type == "call" else max(strike - S, 0.0)
        return float(engine.price(self.model, S, strike, T, self.r, self.dividend_yield(symbol),
                                  max(iv, IV_FLOOR), option_type == "call"))


class LiveContext(MarketContext):
    kind = "live"

    def __init__(self, md, r: float, model: str, exec_cfg: dict, today: date | None = None):
        self.md = md
        self.r = r
        self.model = model
        self.exec = exec_cfg
        self.today = today or date.today()
        self._div = {}

    def spot(self, symbol):
        env = self.md.quote(symbol)
        return float(env["data"]["price"]), env["quality"]

    def next_dividend(self, symbol, after, until):
        try:
            sch = self.md.dividend_schedule(symbol)
        except Exception:
            return None
        for e in sch.get("projected", []):
            d = date.fromisoformat(e["ex_date"])
            if after < d <= until:
                return d, float(e["amount"]), "projected"
        return None

    def dividend_yield(self, symbol):
        if symbol not in self._div:
            self._div[symbol] = self.md.dividend_yield(symbol)[0]
        return self._div[symbol]

    def option_quote(self, symbol, option_type, strike, expiration, ref_iv=None):
        row, quality = None, "model"
        try:
            env = self.md.chain(symbol, expiration.isoformat(), self.model)
            quality = env["quality"]
            for r_ in env["data"]:
                if r_["option_type"] == option_type and abs(r_["strike"] - strike) < 1e-6:
                    row = r_
                    break
        except Exception:
            row = None
        if row and row.get("bid") and row.get("ask") and row["ask"] >= row["bid"] > 0:
            return OptionPx(row["bid"], row["ask"], (row["bid"] + row["ask"]) / 2, row.get("iv"), quality,
                            "market", row.get("contract_symbol"), row.get("multiplier") or 100.0)
        iv = (row or {}).get("iv") or ref_iv or 0.30
        theo = self.theoretical(symbol, option_type, strike, expiration, iv)
        bid, ask = modeled_quote(theo, self.exec["modeled_spread_pct"], self.exec["tick_size"])
        return OptionPx(bid, ask, theo, iv, "model", "model", (row or {}).get("contract_symbol"))


class SimulationContext(MarketContext):
    """state: {symbol: {"spot": float, "iv_shift": float, "base_iv": float, "div": float}}"""
    kind = "simulation"

    def __init__(self, state: dict, today: date, r: float, model: str, exec_cfg: dict):
        self.state = state
        self.today = today
        self.r = r
        self.model = model
        self.exec = exec_cfg

    def spot(self, symbol):
        if symbol not in self.state:
            raise KeyError(f"{symbol} is not part of this simulation")
        return float(self.state[symbol]["spot"]), "simulated"

    def dividend_yield(self, symbol):
        return float(self.state.get(symbol, {}).get("div", 0.0))

    def iv_shift(self, symbol):
        return float(self.state.get(symbol, {}).get("iv_shift", 0.0))

    def next_dividend(self, symbol, after, until):
        for e in self.state.get(symbol, {}).get("dividends", []):
            d = date.fromisoformat(e["date"])
            if after < d <= until:
                return d, float(e["amount"]), "simulated schedule"
        return None

    def option_quote(self, symbol, option_type, strike, expiration, ref_iv=None):
        base = ref_iv if ref_iv else self.state.get(symbol, {}).get("base_iv", 0.25)
        iv = max(base + self.iv_shift(symbol), IV_FLOOR)
        theo = self.theoretical(symbol, option_type, strike, expiration, iv)
        bid, ask = modeled_quote(theo, self.exec["modeled_spread_pct"], self.exec["tick_size"])
        return OptionPx(bid, ask, theo, iv, "simulated", "model")
