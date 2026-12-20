"""Offline SIMULATED market.

This provider never pretends to be real data. It serves *synthetic
instruments* whose spot price, volatility level and skew the user defines in
Settings (a "DEMO" instrument is always present). Option chains are generated
with the pricing engine (BAW American) from that user-defined volatility
surface, with a modelled bid/ask spread. Volume and open interest are not
invented - they are returned as null. Every response is labelled SIMULATED.
"""
from __future__ import annotations

import hashlib
import math
from datetime import date, timedelta

import numpy as np

from ...pricing import baw_price
from ...strategy.templates import standard_strike_step
from ..base import Bar, DataQuality, MarketDataProvider, OptionQuote, Quote, SearchResult, SymbolNotFound

DEFAULT_INSTRUMENTS = {"DEMO": {"name": "Demo synthetic ETF (simulated)", "spot": 100.0, "iv": 0.22,
                                "skew": 0.12, "div_yield": 0.0}}


def third_friday(y, m):
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def standard_expirations(today: date, weeklies: int = 8, months: int = 12) -> list[date]:
    exps = set()
    d = today + timedelta(days=(4 - today.weekday()) % 7 or 7)
    for i in range(weeklies):
        exps.add(d + timedelta(weeks=i))
    y, m = today.year, today.month
    for i in range(months + 1):
        mm = (m - 1 + i) % 12 + 1
        yy = y + (m - 1 + i) // 12
        f = third_friday(yy, mm)
        if f > today:
            exps.add(f)
    exps.add(third_friday(today.year + 1, 1))
    exps.add(third_friday(today.year + 2, 1))
    return sorted(exps)


def surface_iv(base_iv, skew, S, K, T):
    """Stylised equity surface: put skew in log-moneyness, mild smile, flat term."""
    k = math.log(K / S) / max(math.sqrt(T), 0.1)
    return max(0.04, base_iv * (1 - skew * k + 0.5 * skew * k * k * 0.5))


class SimulatedProvider(MarketDataProvider):
    id = "simulated"
    name = "Simulated (offline)"
    requires_key = False
    capabilities = {"search", "quote", "history", "expirations", "chain", "dividends"}
    quality = DataQuality.SIMULATED
    calls_per_minute = 100000
    notes = "Synthetic instruments with user-defined spot/vol. Not market data."

    def __init__(self, instruments=None, rates=None, today=None, **_):
        self._instruments = instruments or (lambda: DEFAULT_INSTRUMENTS)
        self._rates = rates or (lambda: (0.04, 0.0))
        self._today = today or date.today

    def instruments(self) -> dict:
        d = dict(DEFAULT_INSTRUMENTS)
        d.update(self._instruments() or {})
        return d

    def _get(self, symbol):
        inst = self.instruments().get(symbol.upper())
        if not inst:
            raise SymbolNotFound(f"Simulated: no synthetic instrument {symbol}. Create one in Settings.")
        return inst

    def search(self, query):
        q = query.upper()
        return [SearchResult(s, v.get("name") or f"{s} (simulated)", "simulated", "SIM")
                for s, v in self.instruments().items() if q in s or q in (v.get("name") or "").upper()]

    def quote(self, symbol):
        inst = self._get(symbol)
        return Quote(symbol=symbol.upper(), price=float(inst["spot"]), name=inst.get("name"), asset_type="simulated")

    def history(self, symbol, start, end):
        """Deterministic synthetic GBM history ending at the current synthetic spot."""
        inst = self._get(symbol)
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        days = [d for d in days if d.weekday() < 5]
        if not days:
            return []
        seed = int(hashlib.sha256(symbol.upper().encode()).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)
        sig = inst.get("iv", 0.2)
        rets = rng.normal(-0.5 * sig ** 2 / 252, sig / math.sqrt(252), len(days))
        path = np.exp(np.cumsum(rets[::-1]))[::-1]
        closes = inst["spot"] / path * path[-1]
        return [Bar(d.isoformat(), float(c), float(c * 1.005), float(c * 0.995), float(c), None)
                for d, c in zip(days, closes)]

    def expirations(self, symbol):
        self._get(symbol)
        return [d.isoformat() for d in standard_expirations(self._today())]

    def dividend_yield(self, symbol):
        return float(self._get(symbol).get("div_yield", 0.0))

    def dividends(self, symbol):
        """Synthetic quarterly dividends implied by the instrument's yield (simulated)."""
        inst = self._get(symbol)
        y = float(inst.get("div_yield", 0.0))
        if y <= 0:
            return []
        amt = round(inst["spot"] * y / 4, 4)
        today = self._today()
        out = []
        for yy in (today.year - 2, today.year - 1, today.year):
            for mm in (3, 6, 9, 12):
                d = date(yy, mm, 15)
                if today - timedelta(days=730) <= d < today:
                    out.append({"ex_date": d.isoformat(), "amount": amt})
        return out

    def chain(self, symbol, expiration):
        inst = self._get(symbol)
        S = float(inst["spot"])
        exp = date.fromisoformat(expiration)
        T = max((exp - self._today()).days, 0) / 365.0
        if T <= 0:
            return []
        r, _ = self._rates()
        q = float(inst.get("div_yield", 0.0))
        step = standard_strike_step(S)
        lo, hi = S * 0.6, S * 1.4
        n_steps = (hi - lo) / step
        if n_steps > 80:
            step *= math.ceil(n_steps / 80)
        strikes = np.arange(math.ceil(lo / step) * step, hi + step / 2, step)
        out = []
        for typ in ("call", "put"):
            ivs = np.array([surface_iv(inst["iv"], inst.get("skew", 0.1), S, K, T) for K in strikes])
            mids = baw_price(S, strikes, T, r, q, ivs, typ == "call")
            for K, iv, mid in zip(strikes, ivs, mids):
                half = max(0.01, 0.015 * mid + 0.01)
                bid = max(0.0, round(mid - half, 2))
                ask = round(mid + half, 2)
                ymd = exp.strftime("%y%m%d")
                occ = f"{symbol.upper()}{ymd}{'C' if typ == 'call' else 'P'}{int(round(K * 1000)):08d}"
                out.append(OptionQuote(contract_symbol=occ, underlying=symbol.upper(), option_type=typ,
                                       strike=float(K), expiration=expiration, bid=bid, ask=ask, last=None,
                                       volume=None, open_interest=None, provider_iv=float(iv),
                                       extra={"model_mid": float(mid), "simulated": True}))
        return out

    def describe(self):
        return {"id": self.id, "name": self.name, "requires_key": False, "quality": self.quality.value,
                "capabilities": sorted(self.capabilities), "notes": self.notes, "cost": "Free (offline)."}
