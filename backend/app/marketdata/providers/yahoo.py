"""Yahoo Finance via the open-source ``yfinance`` library.

Cost: free, no key. Caveats (shown in the UI):
  * Unofficial: Yahoo can change or block the endpoints without notice.
  * Option quotes are delayed (typically 15 min) and have IV but no Greeks;
    the application computes Greeks itself.
  * Yahoo's terms restrict use to personal, non-commercial purposes.
"""
from __future__ import annotations

from datetime import date, timedelta

from ..base import (Bar, DataQuality, MarketDataProvider, OptionQuote, ProviderError, Quote,
                    SearchResult, SymbolNotFound, fnum)

US_EXCHANGES = {"NMS", "NYQ", "NGM", "NCM", "ASE", "PCX", "BTS", "NAS", "NYS", "PNK", "CXI", "OPR"}


class YahooProvider(MarketDataProvider):
    id = "yahoo"
    name = "Yahoo Finance (yfinance)"
    requires_key = False
    capabilities = {"search", "quote", "history", "expirations", "chain", "dividends"}
    quality = DataQuality.DELAYED
    calls_per_minute = 60
    notes = "Free, unofficial, delayed. IV provided, no Greeks. Personal use only."

    def __init__(self, yf_module=None, **_):
        if yf_module is None:
            try:
                import yfinance as yf_module  # noqa: N813
            except ImportError as e:  # pragma: no cover
                raise ProviderError("yfinance is not installed") from e
        self.yf = yf_module

    def _ticker(self, symbol, fresh: bool = False):
        # A new Ticker object issues a new request; yfinance manages the cookie/crumb session itself.
        return self.yf.Ticker(symbol)

    def search(self, query):
        try:
            res = self.yf.Search(query, max_results=15, news_count=0).quotes
        except Exception as e:
            raise ProviderError(f"Yahoo search failed: {e}") from e
        out = []
        for r in res or []:
            qt = (r.get("quoteType") or "").upper()
            if qt not in ("EQUITY", "ETF"):
                continue
            ex = r.get("exchange")
            if ex and ex not in US_EXCHANGES:
                continue
            out.append(SearchResult(r["symbol"], r.get("longname") or r.get("shortname") or r["symbol"],
                                    "etf" if qt == "ETF" else "stock", r.get("exchDisp") or ex))
        return out

    def quote(self, symbol):
        t = self._ticker(symbol)
        try:
            fi = t.fast_info
            price = fnum(fi.get("lastPrice") if hasattr(fi, "get") else fi.last_price)
            prev = fnum(fi.get("previousClose") if hasattr(fi, "get") else fi.previous_close)
            mcap = fnum(fi.get("marketCap") if hasattr(fi, "get") else getattr(fi, "market_cap", None))
            vol = fnum(fi.get("lastVolume") if hasattr(fi, "get") else getattr(fi, "last_volume", None))
            qtype = (fi.get("quoteType") if hasattr(fi, "get") else None) or ""
        except Exception as e:
            raise SymbolNotFound(f"Yahoo: no quote for {symbol} ({e})") from e
        if not price:
            raise SymbolNotFound(f"Yahoo: no quote for {symbol}")
        name = None
        try:
            info = t.info or {}
            name = info.get("longName") or info.get("shortName")
            qtype = qtype or info.get("quoteType", "")
            mcap = mcap or fnum(info.get("marketCap"))
        except Exception:
            pass
        chg = price - prev if prev else None
        return Quote(symbol=symbol.upper(), price=price, name=name,
                     asset_type="etf" if str(qtype).upper() == "ETF" else "stock",
                     change=chg, change_pct=(chg / prev * 100) if prev else None, volume=vol,
                     market_cap=mcap, prev_close=prev)

    def history(self, symbol, start: date, end: date):
        try:
            df = self._ticker(symbol).history(start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                                              interval="1d", auto_adjust=False)
        except Exception as e:
            raise ProviderError(f"Yahoo history failed: {e}") from e
        out = []
        for idx, row in df.iterrows():
            out.append(Bar(idx.date().isoformat(), fnum(row["Open"]), fnum(row["High"]), fnum(row["Low"]),
                           fnum(row["Close"]), fnum(row.get("Volume"))))
        return out

    EMPTY_OPTIONS_HINT = ("Yahoo often withholds option data from cloud servers (it works from home networks). "
                          "On a server, add a Tradier key (OPTIONS_LAB_TRADIER_KEY) or another options provider.")

    def expirations(self, symbol):
        """Yahoo answers a blocked or throttled options request with an empty list, not an error.
        An empty list is therefore treated as a failure (retried once with a fresh session) so that the
        next provider is tried and the user sees why - never shown as 'this symbol has no options'."""
        import time
        try:
            exps = list(self._ticker(symbol).options)
            if not exps:
                time.sleep(1.0)
                exps = list(self._ticker(symbol, fresh=True).options)
        except Exception as e:
            raise ProviderError(f"Yahoo expirations failed: {e}") from e
        if not exps:
            raise ProviderError(f"Yahoo returned no option expirations for {symbol.upper()}. Either the symbol has "
                                f"no listed options, or {self.EMPTY_OPTIONS_HINT}")
        return exps

    def chain(self, symbol, expiration):
        try:
            ch = self._ticker(symbol).option_chain(expiration)
        except Exception as e:
            raise ProviderError(f"Yahoo option chain failed: {e}") from e
        if (ch.calls is None or ch.calls.empty) and (ch.puts is None or ch.puts.empty):
            raise ProviderError(f"Yahoo returned an empty option chain for {symbol.upper()} {expiration}. "
                                + self.EMPTY_OPTIONS_HINT)
        out = []
        for typ, df in (("call", ch.calls), ("put", ch.puts)):
            for _, r in df.iterrows():
                size = str(r.get("contractSize", "REGULAR")).upper()
                out.append(OptionQuote(
                    contract_symbol=r["contractSymbol"], underlying=symbol.upper(), option_type=typ,
                    strike=fnum(r["strike"]), expiration=expiration,
                    bid=fnum(r.get("bid")), ask=fnum(r.get("ask")), last=fnum(r.get("lastPrice")),
                    volume=fnum(r.get("volume")), open_interest=fnum(r.get("openInterest")),
                    multiplier=100.0 if size == "REGULAR" else 100.0,
                    provider_iv=fnum(r.get("impliedVolatility")),
                    extra={"contract_size": size, "last_trade": str(r.get("lastTradeDate"))}))
        return out

    def dividend_yield(self, symbol):
        """Trailing-12-month cash dividends / current price (continuous-yield approximation)."""
        try:
            t = self._ticker(symbol)
            divs = t.dividends
            if divs is None or len(divs) == 0:
                return 0.0
            last = divs.index.max()
            recent = divs[divs.index > last - timedelta(days=365)]
            price = fnum(t.fast_info.get("lastPrice"))
            if not price:
                return None
            return float(recent.sum()) / price
        except Exception:
            return None

    def dividends(self, symbol):
        try:
            divs = self._ticker(symbol).dividends
        except Exception as e:
            raise ProviderError(f"Yahoo dividends failed: {e}") from e
        if divs is None or len(divs) == 0:
            return []
        return [{"ex_date": idx.date().isoformat(), "amount": float(v)} for idx, v in divs.items()]

    def describe(self):
        return {"id": self.id, "name": self.name, "requires_key": False, "quality": self.quality.value,
                "capabilities": sorted(self.capabilities), "notes": self.notes, "cost": "Free (unofficial)."}
