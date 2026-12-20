"""Alpha Vantage (https://www.alphavantage.co).

Cost: free key = 25 requests/day (search, end-of-day quotes, compact daily
history). Premium $49.99-$249.99/month (75-1,200 requests/min). Option chains
(REALTIME_OPTIONS / HISTORICAL_OPTIONS) are premium-only, so the chain
capability is enabled only when ``premium=True`` is configured.
"""
from __future__ import annotations

from datetime import date

from ..base import (Bar, DataQuality, NotSupported, OptionQuote, ProviderError, Quote, RateLimited,
                    SearchResult, SymbolNotFound, fnum)
from .http_base import HttpProvider


class AlphaVantageProvider(HttpProvider):
    id = "alphavantage"
    name = "Alpha Vantage"
    requires_key = True
    base_url = "https://www.alphavantage.co/query"
    notes = "Free: 25 requests/day. Options chains require a premium plan."

    def __init__(self, api_key=None, client=None, premium: bool = False, **opts):
        super().__init__(api_key, client, **opts)
        self.premium = premium
        self.capabilities = {"search", "quote", "history"} | ({"expirations", "chain", "greeks"} if premium else set())
        self.quality = DataQuality.DELAYED if premium else DataQuality.END_OF_DAY
        self.calls_per_minute = 75 if premium else 5
        self.per_day = None if premium else 25
        self._chain_cache: dict[str, list] = {}

    def q(self, **params):
        params["apikey"] = self.api_key
        d = self.get("", params)
        if isinstance(d, dict):
            msg = d.get("Note") or d.get("Information")
            if msg and len(d) <= 2:
                if "premium" in msg.lower():
                    raise NotSupported(f"Alpha Vantage: {msg[:160]}")
                raise RateLimited(f"Alpha Vantage: {msg[:160]}")
            if "Error Message" in d:
                raise SymbolNotFound(f"Alpha Vantage: {d['Error Message'][:160]}")
        return d

    def search(self, query):
        d = self.q(function="SYMBOL_SEARCH", keywords=query)
        out = []
        for m in d.get("bestMatches", []):
            if m.get("4. region") != "United States":
                continue
            t = (m.get("3. type") or "").lower()
            out.append(SearchResult(m["1. symbol"], m.get("2. name", ""), "etf" if t == "etf" else "stock"))
        return out

    def quote(self, symbol):
        d = self.q(function="GLOBAL_QUOTE", symbol=symbol).get("Global Quote") or {}
        if not d.get("05. price"):
            raise SymbolNotFound(f"Alpha Vantage: {symbol} not found")
        return Quote(symbol=d.get("01. symbol", symbol), price=fnum(d["05. price"]), volume=fnum(d.get("06. volume")),
                     prev_close=fnum(d.get("08. previous close")), change=fnum(d.get("09. change")),
                     change_pct=fnum(d.get("10. change percent")))

    def history(self, symbol, start: date, end: date):
        size = "full" if self.premium else "compact"
        d = self.q(function="TIME_SERIES_DAILY", symbol=symbol, outputsize=size)
        ts = d.get("Time Series (Daily)") or {}
        out = []
        for ds, v in sorted(ts.items()):
            if start.isoformat() <= ds <= end.isoformat():
                out.append(Bar(ds, fnum(v["1. open"]), fnum(v["2. high"]), fnum(v["3. low"]), fnum(v["4. close"]),
                               fnum(v.get("5. volume"))))
        return out

    def _all_options(self, symbol):
        if not self.premium:
            raise NotSupported("Alpha Vantage option chains require a premium plan")
        if symbol not in self._chain_cache:
            d = self.q(function="REALTIME_OPTIONS", symbol=symbol, require_greeks="true")
            rows = d.get("data")
            if rows is None:
                raise ProviderError("Alpha Vantage: unexpected options response")
            self._chain_cache[symbol] = rows
        return self._chain_cache[symbol]

    def expirations(self, symbol):
        return sorted({r["expiration"] for r in self._all_options(symbol)})

    def chain(self, symbol, expiration):
        out = []
        for r in self._all_options(symbol):
            if r.get("expiration") != expiration:
                continue
            out.append(OptionQuote(
                contract_symbol=r.get("contractID", ""), underlying=symbol, option_type=r.get("type", "call"),
                strike=fnum(r.get("strike")), expiration=expiration, bid=fnum(r.get("bid")), ask=fnum(r.get("ask")),
                last=fnum(r.get("last")), volume=fnum(r.get("volume")), open_interest=fnum(r.get("open_interest")),
                provider_iv=fnum(r.get("implied_volatility")),
                provider_greeks={k: fnum(r.get(k)) for k in ("delta", "gamma", "theta", "vega", "rho")}))
        self._chain_cache.pop(symbol, None) if not out else None
        return out

    def describe(self):
        return {"id": self.id, "name": self.name, "requires_key": True, "quality": self.quality.value,
                "capabilities": sorted(self.capabilities), "premium": self.premium, "notes": self.notes,
                "cost": "Free 25 req/day; premium $49.99-$249.99/month (options need premium)."}
