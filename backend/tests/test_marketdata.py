"""Market data layer tests.

Provider adapters are exercised against canned responses in the documented
response formats (httpx.MockTransport) - no network access is used. Live
behaviour must still be confirmed with real keys on the user's machine.
"""
import json
from datetime import date, timedelta

import httpx
import numpy as np
import pandas as pd
import pytest

from app.marketdata.base import DataQuality, NotSupported, ProviderError, RateLimited
from app.marketdata.cache import Cache
from app.marketdata.providers.alphavantage import AlphaVantageProvider
from app.marketdata.providers.fmp import FMPProvider
from app.marketdata.providers.massive import MassiveProvider
from app.marketdata.providers.simulated import SimulatedProvider, standard_expirations
from app.marketdata.providers.tradier import TradierProvider
from app.marketdata.providers.yahoo import YahooProvider
from app.marketdata.ratelimit import RateLimiter
from app.marketdata.service import MarketDataService, enrich_chain
from app.pricing import baw_price, implied_vol
from app.pricing.iv_vector import implied_vol_vector


def mock_client(routes):
    def handler(request: httpx.Request):
        for frag, payload in routes.items():
            if frag in str(request.url):
                status = 200
                if isinstance(payload, tuple):
                    status, payload = payload
                return httpx.Response(status, json=payload)
        return httpx.Response(404, json={})
    return httpx.Client(transport=httpx.MockTransport(handler))


# ---------------------------------------------------------- Tradier ------
def test_tradier_parsing_single_and_list_results():
    routes = {
        "/markets/lookup": {"securities": {"security": {"symbol": "SPY", "exchange": "P", "type": "etf",
                                                         "description": "SPDR S&P 500"}}},
        "/markets/search": {"securities": None},
        "/markets/quotes": {"quotes": {"quote": {"symbol": "SPY", "description": "SPDR S&P 500", "last": 600.5,
                                                  "change": 2.5, "change_percentage": 0.42, "volume": 1000,
                                                  "bid": 600.4, "ask": 600.6, "prevclose": 598.0, "type": "etf"}}},
        "/markets/options/expirations": {"expirations": {"date": ["2026-02-20", "2026-03-20"]}},
        "/markets/options/chains": {"options": {"option": [
            {"symbol": "SPY260220C00600000", "strike": 600, "bid": 10.1, "ask": 10.3, "last": 10.2,
             "volume": 50, "open_interest": 1200, "option_type": "call", "expiration_date": "2026-02-20",
             "contract_size": 100, "greeks": {"delta": 0.52, "gamma": 0.01, "theta": -0.2, "vega": 0.6,
                                              "rho": 0.2, "mid_iv": 0.18, "updated_at": "x"}},
            {"symbol": "SPY260220P00600000", "strike": 600, "bid": 9.0, "ask": 9.2, "option_type": "put",
             "expiration_date": "2026-02-20", "contract_size": 100, "greeks": None}]}},
        "/markets/history": {"history": {"day": [{"date": "2026-01-02", "open": 1, "high": 2, "low": 0.5,
                                                   "close": 1.5, "volume": 10}]}},
    }
    p = TradierProvider("tok", client=mock_client(routes))
    assert p.quality == DataQuality.DELAYED and "sandbox" in p.base_url
    assert p.search("SPY")[0].symbol == "SPY"
    q = p.quote("SPY")
    assert q.price == 600.5 and q.change_pct == 0.42 and q.asset_type == "etf"
    assert p.expirations("SPY") == ["2026-02-20", "2026-03-20"]
    ch = p.chain("SPY", "2026-02-20")
    assert len(ch) == 2 and ch[0].provider_iv == 0.18 and ch[0].provider_greeks["delta"] == 0.52
    assert ch[1].provider_greeks is None
    assert p.history("SPY", date(2026, 1, 1), date(2026, 1, 5))[0].close == 1.5
    assert TradierProvider("tok", environment="production").quality == DataQuality.REALTIME


def test_tradier_without_key_raises_auth():
    from app.marketdata.base import AuthError
    with pytest.raises(AuthError):
        TradierProvider(None, client=mock_client({})).quote("SPY")


# ---------------------------------------------------------- Massive ------
def test_massive_basic_plan_and_paywalled_chain():
    routes = {
        "/v3/reference/tickers": {"results": [{"ticker": "NVDA", "name": "NVIDIA", "type": "CS",
                                               "primary_exchange": "XNAS"},
                                              {"ticker": "NVDL", "name": "2x NVDA", "type": "ETF"}]},
        "/v2/aggs/ticker/NVDA/prev": {"results": [{"o": 180, "c": 182.5, "v": 5e7}]},
        "/v2/aggs/ticker/NVDA/range": {"results": [{"t": 1767571200000, "o": 1, "h": 2, "l": 0.5, "c": 1.5,
                                                    "v": 3}]},
        "/v3/snapshot/options/NVDA": (403, {"status": "NOT_AUTHORIZED"}),
    }
    p = MassiveProvider("k", client=mock_client(routes), plan="basic")
    assert p.quality == DataQuality.END_OF_DAY and p.calls_per_minute == 5
    s = p.search("nvda")
    assert s[0].symbol == "NVDA" and s[1].asset_type == "etf"
    assert p.quote("NVDA").price == 182.5
    assert p.history("NVDA", date(2026, 1, 1), date(2026, 1, 10))[0].date == "2026-01-05"
    with pytest.raises(NotSupported):
        p.chain("NVDA", "2026-02-20")


def test_massive_chain_snapshot_parsing():
    routes = {"/v3/snapshot/options/QQQ": {"results": [{
        "details": {"contract_type": "put", "strike_price": 500, "expiration_date": "2026-02-20",
                    "ticker": "O:QQQ260220P00500000", "shares_per_contract": 100},
        "last_quote": {"bid": 8.1, "ask": 8.3}, "day": {"close": 8.2, "volume": 900},
        "open_interest": 4000, "implied_volatility": 0.21,
        "greeks": {"delta": -0.45, "gamma": 0.01, "theta": -0.3, "vega": 0.7}}]}}
    p = MassiveProvider("k", client=mock_client(routes), plan="developer")
    ch = p.chain("QQQ", "2026-02-20")
    assert ch[0].option_type == "put" and ch[0].bid == 8.1 and ch[0].provider_greeks["delta"] == -0.45


# ----------------------------------------------------- Alpha Vantage ------
def test_alphavantage_free_tier_and_limits():
    routes = {"SYMBOL_SEARCH": {"bestMatches": [
        {"1. symbol": "TSLA", "2. name": "Tesla Inc", "3. type": "Equity", "4. region": "United States"},
        {"1. symbol": "TL0.DEX", "2. name": "Tesla", "3. type": "Equity", "4. region": "XETRA"}]},
        "GLOBAL_QUOTE": {"Global Quote": {"01. symbol": "TSLA", "05. price": "400.10", "06. volume": "100",
                                          "08. previous close": "395.00", "09. change": "5.10",
                                          "10. change percent": "1.2911%"}}}
    p = AlphaVantageProvider("k", client=mock_client(routes))
    assert "chain" not in p.capabilities and p.per_day == 25
    assert [r.symbol for r in p.search("tesla")] == ["TSLA"]
    q = p.quote("TSLA")
    assert q.price == 400.10 and q.change_pct == pytest.approx(1.2911)
    with pytest.raises(NotSupported):
        p.chain("TSLA", "2026-02-20")
    limited = AlphaVantageProvider("k", client=mock_client({"GLOBAL_QUOTE": {"Note": "Thank you for using "
                                                             "Alpha Vantage! Our standard API rate limit is 25"}}))
    with pytest.raises(RateLimited):
        limited.quote("TSLA")


def test_alphavantage_premium_chain():
    routes = {"REALTIME_OPTIONS": {"data": [
        {"contractID": "AAPL260220C00200000", "symbol": "AAPL", "expiration": "2026-02-20", "strike": "200",
         "type": "call", "last": "5", "bid": "4.9", "ask": "5.1", "volume": "10", "open_interest": "100",
         "implied_volatility": "0.25", "delta": "0.5", "gamma": "0.02", "theta": "-0.1", "vega": "0.3",
         "rho": "0.1"}]}}
    p = AlphaVantageProvider("k", client=mock_client(routes), premium=True)
    assert p.expirations("AAPL") == ["2026-02-20"]
    assert p.chain("AAPL", "2026-02-20")[0].provider_greeks["vega"] == 0.3


# --------------------------------------------------------------- FMP ------
def test_fmp_quote_and_no_options():
    routes = {"/quote": [{"symbol": "MSFT", "name": "Microsoft", "price": 480.0, "change": 3,
                          "changePercentage": 0.63, "volume": 2e7, "marketCap": 3.5e12, "previousClose": 477}]}
    p = FMPProvider("k", client=mock_client(routes))
    q = p.quote("MSFT")
    assert q.market_cap == 3.5e12 and q.change_pct == 0.63
    assert not p.supports("chain")
    with pytest.raises(NotSupported):
        p.chain("MSFT", "2026-02-20")


# ------------------------------------------------------------- Yahoo ------
class FakeTicker:
    def __init__(self, sym):
        self.sym = sym
        self.fast_info = {"lastPrice": 250.0, "previousClose": 245.0, "marketCap": 3e12, "lastVolume": 1e6,
                          "quoteType": "EQUITY"}
        self.info = {"longName": "Fake Corp"}
        self.options = ("2026-02-20", "2026-03-20")
        idx = pd.to_datetime(["2025-03-01", "2025-06-01", "2025-09-01", "2025-12-01"])
        self.dividends = pd.Series([0.25, 0.25, 0.25, 0.25], index=idx)

    def option_chain(self, exp):
        cols = dict(contractSymbol=["F260220C00250000"], strike=[250.0], lastPrice=[8.0], bid=[7.9], ask=[8.1],
                    volume=[10], openInterest=[500], impliedVolatility=[0.3], contractSize=["REGULAR"],
                    lastTradeDate=["2026-01-02"])
        df = pd.DataFrame(cols)
        return type("C", (), {"calls": df, "puts": df.assign(contractSymbol=["F260220P00250000"])})

    def history(self, **kw):
        return pd.DataFrame({"Open": [1.0], "High": [2.0], "Low": [0.5], "Close": [1.5], "Volume": [5]},
                            index=pd.to_datetime(["2026-01-02"]))


class FakeYF:
    Ticker = FakeTicker

    class Search:
        def __init__(self, q, **kw):
            self.quotes = [{"symbol": "FAKE", "longname": "Fake Corp", "quoteType": "EQUITY", "exchange": "NMS"},
                           {"symbol": "FAKE.L", "quoteType": "EQUITY", "exchange": "LSE"},
                           {"symbol": "FAKEF", "quoteType": "FUTURE", "exchange": "CME"}]


def test_yahoo_adapter_with_fake_library():
    p = YahooProvider(yf_module=FakeYF)
    assert [r.symbol for r in p.search("fake")] == ["FAKE"]
    q = p.quote("FAKE")
    assert q.price == 250 and q.change == 5 and q.change_pct == pytest.approx(5 / 245 * 100) and q.name == "Fake Corp"
    assert p.expirations("FAKE") == ["2026-02-20", "2026-03-20"]
    ch = p.chain("FAKE", "2026-02-20")
    assert {c.option_type for c in ch} == {"call", "put"} and ch[0].provider_iv == 0.3
    assert p.dividend_yield("FAKE") == pytest.approx(1.0 / 250)
    assert p.history("FAKE", date(2026, 1, 1), date(2026, 1, 3))[0].close == 1.5


# --------------------------------------------------------- Simulated ------
def test_simulated_provider_is_labelled_and_consistent():
    today = date(2026, 1, 5)
    p = SimulatedProvider(today=lambda: today)
    assert p.quality == DataQuality.SIMULATED
    assert p.quote("DEMO").price == 100
    exps = p.expirations("DEMO")
    assert all(date.fromisoformat(e) > today for e in exps)
    ch = p.chain("DEMO", exps[3])
    assert all(c.volume is None and c.open_interest is None for c in ch)  # nothing invented
    assert all(c.bid <= c.extra["model_mid"] <= c.ask for c in ch)
    with pytest.raises(Exception):
        p.quote("AAPL")  # never fabricates a real symbol


def test_standard_expirations_are_fridays():
    for d in standard_expirations(date(2026, 1, 5)):
        assert d.weekday() == 4


# ------------------------------------------------------ rate limiter ------
def test_rate_limiter_blocks_and_daily_cap():
    t = [0.0]
    rl = RateLimiter(per_minute=2, per_day=3, max_wait=0.5, clock=lambda: t[0], sleep=lambda s: None)
    rl.acquire()
    rl.acquire()
    with pytest.raises(RateLimited):
        rl.acquire()  # next token in 30s > max_wait
    t[0] += 30
    rl.acquire()
    t[0] += 100
    with pytest.raises(RateLimited):
        rl.acquire()  # daily cap


# ------------------------------------------------------------ service -----
class Boom(YahooProvider):
    def __init__(self):
        super().__init__(yf_module=FakeYF)

    def quote(self, s):
        raise ProviderError("down")


def test_service_fallback_cache_and_stale(tmp_path):
    cache = Cache(tmp_path / "c.db")
    good = YahooProvider(yf_module=FakeYF)
    state = {"yahoo": good}
    fmp = FMPProvider("k", client=mock_client({"/quote": [{"symbol": "FAKE", "price": 251.0}]}))

    def factory(pid):
        if pid == "yahoo":
            return state["yahoo"]
        if pid == "fmp":
            return fmp
        return None

    svc = MarketDataService({"primary": "yahoo", "fallbacks": ["fmp"]}, None, cache, provider_factory=factory)
    q1 = svc.quote("FAKE")
    assert q1["provider"] == "yahoo" and q1["quality"] == "delayed" and not q1["cached"]
    assert svc.quote("FAKE")["cached"] is True
    # Primary down -> fallback provider used, with a warning
    cache.clear()
    svc.providers["yahoo"] = Boom()
    q2 = svc.quote("FAKE")
    assert q2["provider"] == "fmp" and q2["data"]["price"] == 251 and q2["warnings"]
    # Everything down -> stale cache served and flagged
    cache.set("yahoo|quote|FAKE", {**q1, "cached": False}, ttl=-1)
    svc.providers["fmp"] = Boom()
    svc.config["fallbacks"] = []
    q3 = svc.quote("FAKE")
    assert q3["stale"] is True and "STALE" in q3["warnings"][-1]


def test_service_never_falls_back_to_simulated(tmp_path):
    def factory(pid):
        if pid == "yahoo":
            return Boom()
        if pid == "simulated":
            return SimulatedProvider()
        return None
    svc = MarketDataService({"primary": "yahoo", "fallbacks": ["simulated"]}, None, Cache(tmp_path / "c.db"),
                            provider_factory=factory)
    with pytest.raises(ProviderError):
        svc.quote("DEMO")


# -------------------------------------------------------- enrichment ------
def test_iv_vector_matches_scalar_solver():
    K = np.array([80, 90, 100, 110, 120.0])
    true_iv = np.array([0.35, 0.30, 0.25, 0.22, 0.21])
    for is_call in (True, False):
        prices = baw_price(100, K, 0.25, 0.04, 0.01, true_iv, is_call)
        vec = implied_vol_vector(prices, 100, K, 0.25, 0.04, 0.01, is_call, "baw")
        for i in range(len(K)):
            sc = implied_vol(float(prices[i]), 100, K[i], 0.25, 0.04, 0.01, is_call, "baw")
            if sc is None:
                assert np.isnan(vec[i])
            else:
                assert vec[i] == pytest.approx(true_iv[i], abs=1e-6) and sc == pytest.approx(vec[i], abs=1e-5)


def test_enrich_chain_recovers_iv_and_flags():
    today = date(2026, 1, 5)
    exp = (today + timedelta(days=45)).isoformat()
    T = 45 / 365
    rows = []
    for K, iv in [(90, 0.30), (100, 0.25), (110, 0.22)]:
        mid = float(baw_price(100, K, T, 0.04, 0.0, iv, True))
        rows.append({"contract_symbol": f"X{K}", "underlying": "X", "option_type": "call", "strike": K,
                     "expiration": exp, "bid": mid - 0.05, "ask": mid + 0.05, "open_interest": 50 if K == 110 else 900,
                     "volume": 10, "provider_iv": None})
    rows.append({"contract_symbol": "X120", "underlying": "X", "option_type": "call", "strike": 120,
                 "expiration": exp, "bid": 0.0, "ask": 0.10, "provider_iv": 0.2})
    out = enrich_chain(rows, 100.0, today, 0.04, 0.0)
    by_k = {r["strike"]: r for r in out}
    assert by_k[100]["iv"] == pytest.approx(0.25, abs=1e-6) and by_k[100]["iv_source"] == "model_from_mid"
    assert by_k[100]["moneyness"] == "ATM" and by_k[90]["moneyness"] == "ITM" and by_k[110]["moneyness"] == "OTM"
    assert "low_open_interest" in by_k[110]["liquidity_flags"]
    assert "no_two_sided_quote" in by_k[120]["liquidity_flags"] and by_k[120]["iv_source"] == "provider"
    assert 0.4 < by_k[100]["greeks"]["delta"] < 0.65


# ------------------------- Yahoo empty option replies (cloud servers) ------
class EmptyOptionsTicker(FakeTicker):
    def __init__(self, sym):
        super().__init__(sym)
        self.options = ()

    def option_chain(self, exp):
        e = pd.DataFrame()
        return type("C", (), {"calls": e, "puts": e})


class EmptyOptionsYF(FakeYF):
    Ticker = EmptyOptionsTicker


def test_yahoo_empty_options_is_an_error_not_no_options(monkeypatch):
    import time as _t
    monkeypatch.setattr(_t, "sleep", lambda s: None)
    p = YahooProvider(yf_module=EmptyOptionsYF)
    assert p.quote("FAKE").price == 250.0          # quotes still work
    with pytest.raises(ProviderError, match="cloud servers"):
        p.expirations("FAKE")
    with pytest.raises(ProviderError, match="empty option chain"):
        p.chain("FAKE", "2026-02-20")


def test_empty_expirations_fall_through_and_are_not_cached(tmp_path, monkeypatch):
    import time as _t
    monkeypatch.setattr(_t, "sleep", lambda s: None)
    state = {"yahoo": YahooProvider(yf_module=EmptyOptionsYF)}

    def factory(pid):
        if pid == "yahoo":
            return state["yahoo"]
        if pid == "simulated":
            return SimulatedProvider()
        return None
    svc = MarketDataService({"primary": "yahoo", "fallbacks": []}, None, Cache(tmp_path / "c.db"),
                            provider_factory=factory)
    with pytest.raises(ProviderError, match="no option expirations"):
        svc.expirations("FAKE")
    # Yahoo recovers: the earlier empty answer must not be served from cache
    state["yahoo"] = YahooProvider(yf_module=FakeYF)
    svc.providers["yahoo"] = state["yahoo"]
    monkeypatch.setattr(svc, "today", lambda: date(2026, 1, 5))
    env = svc.expirations("FAKE")
    assert env["data"] == ["2026-02-20", "2026-03-20"] and env["provider"] == "yahoo"
