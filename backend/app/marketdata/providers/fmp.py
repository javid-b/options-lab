"""Financial Modeling Prep (https://site.financialmodelingprep.com).

Provides search, quotes (with market cap) and daily history. FMP does not
offer US option chains, so it is used for underlying data only.
Free tier: ~250 requests/day, end-of-day oriented.
"""
from __future__ import annotations

from datetime import date

from ..base import Bar, DataQuality, Quote, SearchResult, SymbolNotFound, fnum
from .http_base import HttpProvider

US_EXCHANGES = {"NASDAQ", "NYSE", "AMEX", "NYSE ARCA", "NYSEARCA", "BATS", "CBOE", "NYSE AMERICAN"}


class FMPProvider(HttpProvider):
    id = "fmp"
    name = "Financial Modeling Prep"
    requires_key = True
    base_url = "https://financialmodelingprep.com/stable"
    capabilities = {"search", "quote", "history"}
    quality = DataQuality.END_OF_DAY
    calls_per_minute = 10
    notes = "No options data. Underlying search/quotes/history only. Free tier ~250 requests/day."

    def get(self, path, params=None, url=None):
        params = dict(params or {})
        params["apikey"] = self.api_key
        return super().get(path, params, url)

    def search(self, query):
        out, seen = [], set()
        for path in ("/search-symbol", "/search-name"):
            for r in self.get(path, {"query": query, "limit": 20}) or []:
                ex = (r.get("exchange") or r.get("exchangeShortName") or "").upper()
                if ex and ex not in US_EXCHANGES:
                    continue
                if r["symbol"] in seen:
                    continue
                seen.add(r["symbol"])
                out.append(SearchResult(r["symbol"], r.get("name") or r["symbol"], "stock", ex or None))
        return out

    def quote(self, symbol):
        rows = self.get("/quote", {"symbol": symbol}) or []
        if not rows:
            raise SymbolNotFound(f"FMP: {symbol} not found")
        r = rows[0]
        return Quote(symbol=r["symbol"], price=fnum(r.get("price")), name=r.get("name"),
                     change=fnum(r.get("change")),
                     change_pct=fnum(r.get("changePercentage", r.get("changesPercentage"))),
                     volume=fnum(r.get("volume")), market_cap=fnum(r.get("marketCap")),
                     prev_close=fnum(r.get("previousClose")), exchange=r.get("exchange"))

    def history(self, symbol, start: date, end: date):
        d = self.get("/historical-price-eod/full", {"symbol": symbol, "from": start.isoformat(),
                                                    "to": end.isoformat()})
        rows = d.get("historical", []) if isinstance(d, dict) else (d or [])
        out = [Bar(r["date"], fnum(r["open"]), fnum(r["high"]), fnum(r["low"]), fnum(r["close"]),
                   fnum(r.get("volume"))) for r in rows]
        return sorted(out, key=lambda b: b.date)

    def describe(self):
        return {"id": self.id, "name": self.name, "requires_key": True, "quality": self.quality.value,
                "capabilities": sorted(self.capabilities), "notes": self.notes,
                "cost": "Free tier ~250 req/day; paid plans add real-time and higher limits. No options."}
