"""Modelled option chains (options_source = 'modelled')."""
import math
from datetime import date, timedelta

import numpy as np
import pytest

from app.marketdata.base import Bar, DataQuality, MarketDataProvider, ProviderError, Quote
from app.marketdata.cache import Cache
from app.marketdata.modelled import (INDEX_LIKE, VRP, atm_vol, realised_vol, schedule, smile_vol, strike_grid)
from app.marketdata.service import MarketDataService
from app.pricing import bsm_price
from app.pricing.implied_vol import implied_vol
from app.simulation.calendar import is_trading_day

TODAY = date(2026, 12, 21)   # Monday


def gbm_closes(sigma, n=400, seed=1, s0=100.0):
    rng = np.random.default_rng(seed)
    r = rng.normal(-0.5 * sigma ** 2 / 252, sigma / math.sqrt(252), n)
    return list(s0 * np.exp(np.cumsum(r)))


class FakeEquity(MarketDataProvider):
    """Real-looking provider: quotes and history work, option endpoints refuse (like Yahoo on a cloud server)."""
    id = "yahoo"
    name = "FakeYahoo"
    requires_key = False
    capabilities = {"search", "quote", "history", "expirations", "chain", "dividends"}
    quality = DataQuality.DELAYED
    calls_per_minute = 10000

    def __init__(self, spot=500.0, sigma=0.20, vix=None):
        self.spot, self.sigma, self.vix = spot, sigma, vix
        path = gbm_closes(sigma, s0=spot)
        self.closes = [x * spot / path[-1] for x in path]   # ends exactly at the quoted spot, no jump

    def search(self, q):
        return []

    def quote(self, symbol):
        if symbol.startswith("^"):
            if self.vix is None:
                raise ProviderError("no index")
            return Quote(symbol=symbol, price=self.vix)
        return Quote(symbol=symbol, price=self.spot)

    def history(self, symbol, start, end):
        days = [end - timedelta(days=len(self.closes) - i) for i in range(len(self.closes))]
        return [Bar(date=d.isoformat(), open=c, high=c, low=c, close=c) for d, c in zip(days, self.closes)]

    def expirations(self, symbol):
        raise ProviderError("Yahoo returned no option expirations")

    def chain(self, symbol, expiration):
        raise ProviderError("Yahoo returned an empty option chain")

    def dividend_yield(self, symbol):
        return 0.0

    def dividends(self, symbol):
        return []

    def describe(self):
        return {"id": self.id, "name": self.name}


def make_svc(tmp_path, provider, source="modelled"):
    return MarketDataService({"primary": "yahoo", "fallbacks": [], "options_source": source}, None,
                             Cache(tmp_path / "c.db"), provider_factory=lambda pid: provider if pid == "yahoo" else None,
                             today=lambda: TODAY, rates=lambda: (0.04, 0.0))


# ------------------------------------------------------------ schedule --
def test_schedule_listing_rules_and_holidays():
    exps = schedule("AAPL", TODAY)
    assert all(d > TODAY and is_trading_day(d) for d in exps)
    assert date(2027, 1, 15) in exps          # third Friday of January 2027
    assert date(2028, 1, 21) in exps          # LEAPS: third Friday January 2028
    # Christmas 2026 is a Friday holiday -> that weekly moves to Thursday 24 Dec
    assert date(2026, 12, 24) in exps and date(2026, 12, 25) not in exps
    # Good Friday 2027 (26 Mar) -> Thursday 25 Mar
    assert date(2027, 3, 25) in exps or date(2027, 3, 26) not in exps
    # every non-Friday expiration (outside SPY/QQQ/IWM dailies) is the day before a Friday exchange holiday
    for d in exps:
        if d.weekday() != 4:
            assert d.weekday() == 3 and not is_trading_day(d + timedelta(days=1)), d
    assert date(2026, 12, 31) in exps          # New Year's Day 2027 is a Friday holiday


def test_daily_expirations_for_spy_only():
    spy = schedule("SPY", TODAY)
    aapl = schedule("AAPL", TODAY)
    assert date(2026, 12, 22) in spy and date(2026, 12, 22) not in aapl   # Tuesday


# ----------------------------------------------------------- vol inputs --
def test_realised_vol_recovers_sigma():
    closes = gbm_closes(0.25, n=2000, seed=7)
    assert abs(realised_vol(closes, 1000) - 0.25) < 0.015
    assert realised_vol(closes[:10], 20) is None


def test_realised_vol_ignores_unadjusted_splits():
    closes = gbm_closes(0.25, n=300, seed=3)
    split = closes[:150] + [x / 4 for x in closes[150:]]          # 4-for-1 split, history not adjusted
    rev = closes[:200] + [x * 10 for x in closes[200:]]           # 1-for-10 reverse split
    base = realised_vol(closes, 252)
    assert realised_vol(split, 252) == pytest.approx(base, rel=0.02)
    assert realised_vol(rev, 252) == pytest.approx(base, rel=0.02)
    # an ordinary large move is kept
    jump = closes[:250] + [x * 0.85 for x in closes[250:]]
    assert realised_vol(jump, 252) > base * 1.1


def test_term_structure_and_smile():
    p = {"sigma_30d": 0.30, "sigma_long": 0.20}
    assert atm_vol(p, 30) == pytest.approx(0.30)
    assert atm_vol(p, 3650) == pytest.approx(0.20 + 0.10 * math.sqrt(30 / 3650))
    assert atm_vol(p, 7) > 0.30 and atm_vol(p, 1) <= 0.20 + 0.10 * 2.5 + 1e-12   # capped
    iv = smile_vol(0.20, 0.15, 100, [80, 100, 120], 0.25, 0.0, 0.0)
    assert iv[0] > iv[1] and iv[1] == pytest.approx(0.20, abs=0.01)   # put skew


def test_strike_grid_brackets_spot_on_listing_increments():
    g = strike_grid(500, 0.2, 30 / 365)
    assert g.min() < 500 < g.max() and np.allclose(np.diff(g), 5.0) and len(g) <= 121


# -------------------------------------------------------------- service --
def test_modelled_chain_is_labelled_and_consistent(tmp_path):
    prov = FakeEquity(spot=500.0, sigma=0.20)
    svc = make_svc(tmp_path, prov)
    exps = svc.expirations("AAPL")
    assert exps["quality"] == "modelled" and exps["provider"] == "modelled"
    assert any("MODELLED" in w for w in exps["warnings"])
    exp = next(e for e in exps["data"] if 25 <= (date.fromisoformat(e) - TODAY).days <= 40)
    ch = svc.chain("AAPL", exp)
    assert ch["quality"] == "modelled" and ch["model"]["sigma_30d_source"].startswith("realised vol")
    days = (date.fromisoformat(exp) - TODAY).days
    m = ch["model"]
    expected_30 = (0.6 * m["rv20"] + 0.4 * m["rv60"]) * VRP
    assert m["sigma_30d"] == pytest.approx(expected_30)
    rows = ch["data"]
    assert all(r["volume"] is None and r["open_interest"] is None for r in rows)    # never invented
    assert all(r["bid"] <= r["extra"]["model_mid"] <= r["ask"] and r["bid"] >= 0 for r in rows)
    # with q = 0 an American call equals the European (BSM) value: check ATM call mid
    T = days / 365
    atm = min((r for r in rows if r["option_type"] == "call"), key=lambda r: abs(r["strike"] - 500))
    sig = r_iv = atm["provider_iv"]
    assert atm["extra"]["model_mid"] == pytest.approx(bsm_price(500, atm["strike"], T, 0.04, 0.0, sig, True), rel=1e-4)
    # the IV solver on the model mid recovers the model IV
    assert implied_vol(atm["extra"]["model_mid"], 500, atm["strike"], T, 0.04, 0.0, True, "baw") == pytest.approx(r_iv, abs=1e-4)
    # puts are more expensive in vol terms below spot (skew)
    puts = {r["strike"]: r["provider_iv"] for r in rows if r["option_type"] == "put"}
    assert puts[450.0] > puts[500.0]


def test_vol_index_used_for_spy(tmp_path):
    svc = make_svc(tmp_path, FakeEquity(spot=600.0, sigma=0.15, vix=18.0))
    exp = svc.expirations("SPY")["data"][15]
    ch = svc.chain("SPY", exp)
    assert ch["model"]["sigma_30d"] == pytest.approx(0.18) and "^VIX" in ch["model"]["sigma_30d_source"]
    assert ch["model"]["skew"] == pytest.approx(0.15) and "SPY" in INDEX_LIKE


def test_provider_mode_still_reports_the_refusal(tmp_path):
    svc = make_svc(tmp_path, FakeEquity(), source="provider")
    with pytest.raises(ProviderError, match="no option expirations"):
        svc.expirations("AAPL")
    assert svc.status()["options_source"] == "provider"


def test_modelled_needs_history(tmp_path):
    prov = FakeEquity()
    prov.closes = prov.closes[-5:]
    svc = make_svc(tmp_path, prov)
    exp = svc.expirations("AAPL")["data"][5]
    with pytest.raises(ProviderError, match="Not enough price history"):
        svc.chain("AAPL", exp)


def test_simulated_primary_ignores_modelled_setting(tmp_path):
    from app.marketdata.providers.simulated import SimulatedProvider
    sim = SimulatedProvider(today=lambda: TODAY)
    svc = MarketDataService({"primary": "simulated", "fallbacks": [], "options_source": "modelled"}, None,
                            Cache(tmp_path / "c.db"), provider_factory=lambda pid: sim if pid == "simulated" else None,
                            today=lambda: TODAY)
    assert svc.options_source == "provider"
    assert svc.expirations("DEMO")["quality"] == "simulated"
