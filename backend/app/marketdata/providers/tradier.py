"""Tradier market data (https://docs.tradier.com).

Cost: free sandbox token (15-minute delayed quotes and chains, no Greeks);
real-time data and hourly ORATS Greeks for Tradier Brokerage account holders.
"""
from __future__ import annotations

from datetime import date

from ..base import Bar, DataQuality, OptionQuote, Quote, SearchResult, as_list, fnum
from .http_base import HttpProvider


class TradierProvider(HttpProvider):
    id = "tradier"
    name = "Tradier"
    requires_key = True
    capabilities = {"search", "quote", "history", "expirations", "chain", "greeks"}
    calls_per_minute = 110
    notes = ("Free sandbox token gives 15-min delayed quotes/chains. Production token (Tradier Brokerage "
             "account) gives real-time data plus hourly ORATS Greeks/IV.")

    def __init__(self, api_key=None, client=None, environment: str = "sandbox", **opts):
        super().__init__(api_key, client, **opts)
        self.environment = environment
        self.base_url = ("https://api.tradier.com/v1" if environment == "production"
                         else "https://sandbox.tradier.com/v1")
        self.quality = DataQuality.REALTIME if environment == "production" else DataQuality.DELAYED

    def headers(self):
        return {"Accept": "application/json", "Authorization": f"Bearer {self.api_key}"}

    @staticmethod
    def _atype(t):
        t = (t or "").lower()
        return "etf" if t == "etf" else ("stock" if t in ("stock", "") else t)

    def search(self, query):
        out, seen = [], set()
        for path, key in (("/markets/lookup", "q"), ("/markets/search", "q")):
            data = self.get(path, {key: query, "types": "stock,etf"} if "lookup" in path else {key: query})
            secs = (data or {}).get("securities") or {}
            for s in as_list(secs.get("security") if isinstance(secs, dict) else None):
                sym = s.get("symbol")
                if not sym or sym in seen or (s.get("type") or "stock") not in ("stock", "etf"):
                    continue
                seen.add(sym)
                out.append(SearchResult(sym, s.get("description") or sym, self._atype(s.get("type")),
                                        s.get("exchange")))
            if len(out) >= 15:
                break
        return out[:20]

    def quote(self, symbol):
        data = self.get("/markets/quotes", {"symbols": symbol, "greeks": "false"})
        qs = as_list(((data or {}).get("quotes") or {}).get("quote"))
        if not qs or qs[0].get("last") is None and qs[0].get("prevclose") is None:
            from ..base import SymbolNotFound
            raise SymbolNotFound(f"Tradier: {symbol} not found")
        q = qs[0]
        price = fnum(q.get("last")) or fnum(q.get("prevclose"))
        return Quote(symbol=q.get("symbol", symbol), price=price, name=q.get("description"),
                     asset_type=self._atype(q.get("type")), change=fnum(q.get("change")),
                     change_pct=fnum(q.get("change_percentage")), volume=fnum(q.get("volume")),
                     bid=fnum(q.get("bid")), ask=fnum(q.get("ask")), prev_close=fnum(q.get("prevclose")),
                     exchange=q.get("exch"))

    def history(self, symbol, start: date, end: date):
        data = self.get("/markets/history", {"symbol": symbol, "interval": "daily",
                                             "start": start.isoformat(), "end": end.isoformat()})
        days = as_list(((data or {}).get("history") or {}).get("day"))
        return [Bar(d["date"], fnum(d["open"]), fnum(d["high"]), fnum(d["low"]), fnum(d["close"]),
                    fnum(d.get("volume"))) for d in days]

    def expirations(self, symbol):
        data = self.get("/markets/options/expirations", {"symbol": symbol, "includeAllRoots": "true"})
        return as_list(((data or {}).get("expirations") or {}).get("date"))

    def chain(self, symbol, expiration):
        data = self.get("/markets/options/chains", {"symbol": symbol, "expiration": expiration,
                                                    "greeks": "true"})
        out = []
        for o in as_list(((data or {}).get("options") or {}).get("option")):
            g = o.get("greeks") or None
            pg = None
            if g:
                pg = {k: fnum(g.get(k)) for k in ("delta", "gamma", "theta", "vega", "rho")}
                pg["updated_at"] = g.get("updated_at")
            out.append(OptionQuote(
                contract_symbol=o["symbol"], underlying=symbol, option_type=o["option_type"],
                strike=fnum(o["strike"]), expiration=o.get("expiration_date", expiration),
                bid=fnum(o.get("bid")), ask=fnum(o.get("ask")), last=fnum(o.get("last")),
                volume=fnum(o.get("volume")), open_interest=fnum(o.get("open_interest")),
                multiplier=fnum(o.get("contract_size")) or 100.0,
                provider_iv=fnum((g or {}).get("mid_iv")) or None, provider_greeks=pg))
        return out

    def describe(self):
        return {"id": self.id, "name": self.name, "requires_key": True, "quality": self.quality.value,
                "capabilities": sorted(self.capabilities), "environment": self.environment, "notes": self.notes,
                "cost": "Sandbox: free (delayed). Real-time: Tradier Brokerage account holders."}
