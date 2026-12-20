"""Massive (formerly Polygon.io) market data.

Cost: Stocks Basic free (end-of-day, 5 calls/min); Starter $29/mo and Developer
$79/mo (15-min delayed, unlimited calls); Advanced $199/mo (real-time).
Options data is a separate per-asset-class subscription. The option chain
snapshot endpoint requires a paid options plan; on HTTP 403 the provider
reports NotSupported so the service can fall back.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from ..base import (AuthError, Bar, DataQuality, NotSupported, OptionQuote, Quote, SearchResult,
                    SymbolNotFound, fnum)
from .http_base import HttpProvider

PLAN_QUALITY = {"basic": DataQuality.END_OF_DAY, "starter": DataQuality.DELAYED,
                "developer": DataQuality.DELAYED, "advanced": DataQuality.REALTIME}
PLAN_RATE = {"basic": 5, "starter": 300, "developer": 300, "advanced": 300}


class MassiveProvider(HttpProvider):
    id = "massive"
    name = "Massive (Polygon.io)"
    requires_key = True
    capabilities = {"search", "quote", "history", "expirations", "chain", "greeks", "dividends"}
    notes = "Paid options plan required for chains/Greeks. Free tier: search + end-of-day prices, 5 calls/min."

    def __init__(self, api_key=None, client=None, plan: str = "basic",
                 base_url: str = "https://api.polygon.io", **opts):
        super().__init__(api_key, client, **opts)
        self.plan = plan
        self.base_url = base_url.rstrip("/")
        self.quality = PLAN_QUALITY.get(plan, DataQuality.DELAYED)
        self.calls_per_minute = PLAN_RATE.get(plan, 5)

    def get(self, path, params=None, url=None):
        params = dict(params or {})
        params["apiKey"] = self.api_key
        return super().get(path, params, url)

    def search(self, query):
        data = self.get("/v3/reference/tickers", {"search": query, "market": "stocks", "active": "true",
                                                  "limit": 25})
        out = []
        for t in data.get("results", []):
            typ = (t.get("type") or "").upper()
            at = "etf" if typ in ("ETF", "ETN", "ETV") else ("stock" if typ in ("CS", "ADRC", "PFD", "") else "other")
            out.append(SearchResult(t["ticker"], t.get("name") or t["ticker"], at, t.get("primary_exchange")))
        q = query.upper()
        out.sort(key=lambda r: (r.symbol != q, not r.symbol.startswith(q), len(r.symbol)))
        return out

    def quote(self, symbol):
        if self.plan != "basic":
            try:
                d = self.get(f"/v2/snapshot/locale/us/markets/stocks/tickers/{symbol}")
                t = d.get("ticker") or {}
                last = fnum((t.get("lastTrade") or {}).get("p")) or fnum((t.get("day") or {}).get("c"))
                prev = fnum((t.get("prevDay") or {}).get("c"))
                if last:
                    return Quote(symbol=symbol, price=last, change=fnum(t.get("todaysChange")),
                                 change_pct=fnum(t.get("todaysChangePerc")), volume=fnum((t.get("day") or {}).get("v")),
                                 prev_close=prev, bid=fnum((t.get("lastQuote") or {}).get("p")),
                                 ask=fnum((t.get("lastQuote") or {}).get("P")))
            except AuthError:
                pass
        d = self.get(f"/v2/aggs/ticker/{symbol}/prev", {"adjusted": "true"})
        res = d.get("results") or []
        if not res:
            raise SymbolNotFound(f"Massive: {symbol} not found")
        r = res[0]
        return Quote(symbol=symbol, price=fnum(r["c"]), volume=fnum(r.get("v")),
                     change=fnum(r["c"]) - fnum(r["o"]) if r.get("o") else None)

    def history(self, symbol, start: date, end: date):
        d = self.get(f"/v2/aggs/ticker/{symbol}/range/1/day/{start.isoformat()}/{end.isoformat()}",
                     {"adjusted": "true", "sort": "asc", "limit": 50000})
        out = []
        for r in d.get("results", []) or []:
            dt = datetime.fromtimestamp(r["t"] / 1000, tz=timezone.utc).date().isoformat()
            out.append(Bar(dt, fnum(r["o"]), fnum(r["h"]), fnum(r["l"]), fnum(r["c"]), fnum(r.get("v"))))
        return out

    def expirations(self, symbol):
        exps = set()
        params = {"underlying_ticker": symbol, "expired": "false", "limit": 1000,
                  "expiration_date.gte": date.today().isoformat(), "order": "asc", "sort": "expiration_date"}
        d = self.get("/v3/reference/options/contracts", params)
        pages = 0
        while True:
            for c in d.get("results", []) or []:
                exps.add(c["expiration_date"])
            nxt = d.get("next_url")
            pages += 1
            if not nxt or pages >= 25:
                break
            d = self.get("", url=nxt)
        return sorted(exps)

    def chain(self, symbol, expiration):
        try:
            d = self.get(f"/v3/snapshot/options/{symbol}", {"expiration_date": expiration, "limit": 250})
        except AuthError as e:
            raise NotSupported(f"Massive: option chain snapshot needs a paid options plan ({e})") from e
        out, pages = [], 0
        while True:
            for o in d.get("results", []) or []:
                det = o.get("details") or {}
                lq = o.get("last_quote") or {}
                g = o.get("greeks") or None
                out.append(OptionQuote(
                    contract_symbol=det.get("ticker", ""), underlying=symbol,
                    option_type=det.get("contract_type", "call"), strike=fnum(det.get("strike_price")),
                    expiration=det.get("expiration_date", expiration), bid=fnum(lq.get("bid")),
                    ask=fnum(lq.get("ask")), last=fnum((o.get("last_trade") or {}).get("price"))
                    or fnum((o.get("day") or {}).get("close")),
                    volume=fnum((o.get("day") or {}).get("volume")), open_interest=fnum(o.get("open_interest")),
                    multiplier=fnum(det.get("shares_per_contract")) or 100.0,
                    provider_iv=fnum(o.get("implied_volatility")),
                    provider_greeks={k: fnum(g.get(k)) for k in ("delta", "gamma", "theta", "vega")} if g else None))
            nxt = d.get("next_url")
            pages += 1
            if not nxt or pages >= 20:
                break
            d = self.get("", url=nxt)
        return out

    def dividends(self, symbol):
        d = self.get("/v3/reference/dividends", {"ticker": symbol, "limit": 100, "order": "desc",
                                                 "sort": "ex_dividend_date"})
        out = [{"ex_date": r["ex_dividend_date"], "amount": fnum(r.get("cash_amount"))}
               for r in d.get("results", []) or [] if r.get("ex_dividend_date") and r.get("cash_amount")]
        return sorted(out, key=lambda x: x["ex_date"])

    def describe(self):
        return {"id": self.id, "name": self.name, "requires_key": True, "quality": self.quality.value,
                "capabilities": sorted(self.capabilities), "plan": self.plan, "notes": self.notes,
                "cost": "Stocks: Basic $0 (EOD, 5/min), Starter $29, Developer $79, Advanced $199 /month; "
                        "options plans billed separately."}
