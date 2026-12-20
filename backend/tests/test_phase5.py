"""Phase 5: discrete dividends & early exercise, margin modes, portfolio risk, risk limits,
regime-switching paths and implied-vol surface dynamics."""
from conftest import fresh_engine
import copy
import math
from datetime import date, timedelta

import numpy as np
import pytest

from app.config import DEFAULT_SETTINGS
from app.db import Trade, init_db, make_engine
from app.marketdata.dividends import project_dividends
from app.portfolio import risk as rk
from app.portfolio.account import AccountService, OrderRejected
from app.portfolio.context import SimulationContext
from app.portfolio.limits import evaluate
from app.portfolio.margin_modes import pm_group_requirement
from app.pricing import bsm_price
from app.pricing.dividends import (binomial_discrete_dividends, black_approximation, call_dividend_exercise,
                                   european_with_dividends, put_at_exercise_boundary, pv_dividends)
from app.simulation.montecarlo import leg_sigma
from app.simulation.paths import simulate, stationary
from app.simulation.regimes import preset, seg
from app.simulation.session import SessionManager, session_context
from app.strategy.legs import Leg
from app.strategy.margin import strategy_requirement

TODAY = date(2026, 1, 5)
HULL_DIVS = [(2 / 12, 0.5), (5 / 12, 0.5)]


# ------------------------------------------------------- discrete dividends --
def test_hull_discrete_dividend_european_call():
    # Hull, "Options, Futures and Other Derivatives": S=40, K=40, r=9%, sigma=30%, T=6m,
    # dividends 0.50 at 2 and 5 months -> PV 0.9742, European call 3.67
    assert pv_dividends(HULL_DIVS, 0.09, 0, 0.5) == pytest.approx(0.9742, abs=1e-4)
    assert round(european_with_dividends(40, 40, 0.5, 0.09, 0.3, True, HULL_DIVS), 2) == 3.67
    assert round(black_approximation(40, 40, 0.5, 0.09, 0.3, HULL_DIVS), 2) == 3.67


def test_escrowed_tree_converges_and_american_bounds():
    eu_tree = binomial_discrete_dividends(40, 40, 0.5, 0.09, 0.3, True, HULL_DIVS, steps=2000, american=False)
    assert eu_tree == pytest.approx(european_with_dividends(40, 40, 0.5, 0.09, 0.3, True, HULL_DIVS), abs=3e-3)
    am = binomial_discrete_dividends(40, 40, 0.5, 0.09, 0.3, True, HULL_DIVS, steps=1500)
    assert 3.67 <= am <= 3.75
    amp = binomial_discrete_dividends(40, 40, 0.5, 0.09, 0.3, False, HULL_DIVS, steps=1500)
    assert amp >= european_with_dividends(40, 40, 0.5, 0.09, 0.3, False, HULL_DIVS)
    # no dividends -> American call = European BSM
    assert binomial_discrete_dividends(40, 38, 0.5, 0.05, 0.3, True, [], steps=1500) == pytest.approx(
        float(bsm_price(40, 38, 0.5, 0.05, 0, 0.3, True)), abs=3e-3)


def test_early_exercise_rules():
    assert call_dividend_exercise(110, 90, 20.3, 1.0)       # time value 0.30 < dividend 1.00
    assert not call_dividend_exercise(110, 90, 21.5, 1.0)   # time value 1.50 > dividend
    assert not call_dividend_exercise(85, 90, 0.5, 5.0)     # OTM
    assert put_at_exercise_boundary(50, 100, 50.0) and not put_at_exercise_boundary(95, 100, 6.0)


def test_dividend_projection():
    hist = [{"ex_date": f"{y}-{m:02d}-15", "amount": 0.5} for y in (2024, 2025) for m in (3, 6, 9, 12)]
    p = project_dividends(hist, date(2026, 1, 5), 365)
    assert p["frequency"] == "quarterly" and len(p["projected"]) == 4
    assert all(x["status"] == "projected" and x["amount"] == 0.5 for x in p["projected"])
    old = project_dividends([{"ex_date": "2023-01-01", "amount": 1}], date(2026, 1, 5))
    assert old["projected"] == []


def test_path_drops_by_dividend_on_ex_date():
    assets = [{"symbol": "X", "spot": 100.0, "base_vol": 1e-6, "iv0": 0.2,
               "dividends": [{"date": "2026-01-08", "amount": 2.0}]}]
    c = {"assets": assets, "segments": [seg(mu=0.0)], "shocks": [], "days": 5, "seed": 1,
         "iv_dynamics": {"vol_of_vol": 0.0}}
    res = simulate(c, [0], TODAY)
    k = [d.isoformat() for d in res["dates"]].index("2026-01-08")
    assert res["spot"][0, k - 1, 0] == pytest.approx(100, rel=1e-5)
    assert res["spot"][0, k, 0] == pytest.approx(98, rel=1e-5)
    assert res["dividends"]["X"][0]["day"] == k


def _session_env(assets, days=10):
    db = init_db(fresh_engine())()
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    holder = {}

    def make_svc():
        return AccountService(db, settings, lambda a: session_context(holder["s"], settings))
    mgr = SessionManager(db, settings, make_svc)
    cfg = {"assets": assets, "segments": [seg(mu=0.0)], "shocks": [], "days": days, "rate": 0.05,
           "iv_dynamics": {"vol_of_vol": 0.0, "kappa": 0.0}, "correlation": 0.0}
    sess = mgr.create("t", cfg, 1, 0, TODAY, starting_capital=200000)
    holder["s"] = sess
    return db, mgr, sess, make_svc()


def test_session_dividend_payment_and_early_call_assignment():
    ex = "2026-01-09"
    assets = [{"symbol": "X", "spot": 100.0, "base_vol": 1e-4, "iv0": 0.2, "div": 0.0,
               "dividends": [{"date": ex, "amount": 2.0}]}]
    db, mgr, sess, svc = _session_env(assets)
    acct = mgr.account(sess)
    exp = TODAY + timedelta(days=40)
    cc = svc.submit_order(acct, [Leg(kind="stock", side="buy", quantity=100, symbol="X"),
                                 Leg(kind="option", option_type="call", side="sell", quantity=1, strike=80,
                                     expiration=exp, iv=0.2, symbol="X")], name="covered call")
    hold = svc.submit_order(acct, [Leg(kind="stock", side="buy", quantity=100, symbol="X")], name="shares")
    cash0 = acct.cash
    events = []
    while sess.path["dates"][sess.day_index] < ex:
        events += mgr.step(sess, 1)["events"]
    kinds = [e["event"] for e in events]
    assert "early_assigned" in kinds                      # deep ITM call assigned the day before ex-date
    assert kinds.index("early_assigned") < kinds.index("dividend")
    div_ev = [e for e in events if e["event"] == "dividend"]
    assert len(div_ev) == 1 and div_ev[0]["cash_flow"] == pytest.approx(200.0)  # only the remaining 100 shares
    pf = svc.portfolio(acct, session_context(sess, mgr.settings))
    assert pf["account"]["identity_check"] < 1e-6
    names = {s["name"] for s in pf["strategies"]}
    assert "covered call" not in names and "shares" in names
    assert cash0 + 80 * 100 + 200 == pytest.approx(acct.cash, abs=1e-6)  # strike received + dividend


def test_session_deep_itm_short_put_assigned_early():
    assets = [{"symbol": "Y", "spot": 100.0, "base_vol": 1e-4, "iv0": 0.15, "div": 0.0}]
    db, mgr, sess, svc = _session_env(assets)
    acct = mgr.account(sess)
    acct.settings = {**acct.settings}
    svc.submit_order(acct, [Leg(kind="option", option_type="put", side="sell", quantity=1, strike=150,
                                expiration=TODAY + timedelta(days=120), iv=0.15, symbol="Y")], name="deep put")
    ev = mgr.step(sess, 1)["events"]
    assert any(e["event"] == "early_assigned" and "boundary" in e["reason"] for e in ev)
    pf = svc.portfolio(acct, session_context(sess, mgr.settings))
    assert pf["strategies"][0]["legs"][0]["kind"] == "stock" and pf["account"]["identity_check"] < 1e-6


# ------------------------------------------------------------ margin modes --
def _acct_env(mode="reg_t_strategy", **acct_settings):
    db = init_db(fresh_engine())()
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    state = {"Z": {"spot": 100.0, "iv_shift": 0.0, "base_iv": 0.25, "div": 0.0}}
    svc = AccountService(db, settings, lambda a: SimulationContext(state, TODAY, 0.04, "baw", settings["execution"]))
    acct = svc.create_account("m", 100000, kind="simulation", clock=TODAY,
                              acct_settings={"margin_mode": mode, **acct_settings})
    return db, svc, acct


def opt(t, side, K, qty=1, exp=TODAY + timedelta(days=30), iv=0.25):
    return Leg(kind="option", option_type=t, side=side, quantity=qty, strike=K, expiration=exp, iv=iv, symbol="Z")


def test_pooled_mode_covers_call_with_shares_in_another_strategy():
    for mode, expect_ok in (("reg_t_strategy", False), ("reg_t_pooled", True), ("portfolio", True)):
        db, svc, acct = _acct_env(mode)
        svc.submit_order(acct, [Leg(kind="stock", side="buy", quantity=100, symbol="Z")], name="stock")
        if expect_ok:
            res = svc.submit_order(acct, [opt("call", "sell", 110)], name="call")
            pf = svc.portfolio(acct)
            assert pf["margin"]["mode"] == mode
            if mode == "reg_t_pooled":
                assert pf["account"]["cash_reserved"] == pytest.approx(0.0)
            # cannot sell the shares while they cover the call in another strategy
            stock_leg = next(l["id"] for s in pf["strategies"] if s["name"] == "stock" for l in s["legs"])
            with pytest.raises(OrderRejected):
                svc.close_leg(acct, stock_leg)
        else:
            with pytest.raises(OrderRejected):
                svc.submit_order(acct, [opt("call", "sell", 110)], name="call")


def test_portfolio_margin_values():
    S = 100.0
    put = opt("put", "sell", 95)
    put.entry_price = float(bsm_price(S, 95, 30 / 365, 0.04, 0, 0.25, False))
    r = pm_group_requirement("Z", [put], S, TODAY, 0.04, 0.0, "bsm")
    # worst scenario is -15%: loss = put(85) - put(100) per share x 100
    p85 = float(bsm_price(85, 95, 30 / 365, 0.04, 0, 0.25, False))
    assert r["requirement"] == pytest.approx((p85 - put.entry_price) * 100, rel=1e-9)
    assert r["requirement"] < 95 * 100                                     # far below cash-secured
    cc = pm_group_requirement("Z", [Leg(kind="stock", side="buy", quantity=100, symbol="Z"), opt("call", "sell", 105)],
                              S, TODAY, 0.04, 0.0, "bsm")
    assert cc["requirement"] == pytest.approx(37.5)                         # covered: only the minimum
    spy = pm_group_requirement("SPY", [put], S, TODAY, 0.04, 0.0, "bsm")
    assert spy["range"] == [-0.08, 0.06]
    longs = pm_group_requirement("Z", [opt("call", "buy", 100)], S, TODAY, 0.04, 0.0, "bsm")
    assert longs["requirement"] == 0.0


# ------------------------------------------------------------------- risk --
def _closes(seed=3, n=300, beta=1.5):
    rng = np.random.default_rng(seed)
    days = [date(2025, 1, 1) + timedelta(days=i) for i in range(n)]
    b = 0.01 * rng.standard_normal(n)
    x = beta * b + 0.005 * rng.standard_normal(n)
    return {"B": list(zip(days, 100 * np.exp(np.cumsum(b)))), "X": list(zip(days, 50 * np.exp(np.cumsum(x))))}, b, x


def test_return_stats_beta_and_vol():
    closes, b, x = _closes()
    st = rk.return_stats(closes, "B", 252)
    lb = np.diff(np.log([c for _, c in closes["B"]]))[-252:]
    lx = np.diff(np.log([c for _, c in closes["X"]]))[-252:]
    assert st["beta"]["X"] == pytest.approx(np.cov(lx, lb, ddof=1)[0, 1] / lb.var(ddof=1))
    assert st["vol"]["X"] == pytest.approx(lx.std(ddof=1) * math.sqrt(252))
    assert 1.3 < st["beta"]["X"] < 1.7


def test_var_linear_position_matches_delta_normal_and_stress():
    stock = Leg(kind="stock", side="buy", quantity=1000, symbol="X", entry_price=50.0)
    groups = {"X": {"S": 50.0, "q": 0.0, "legs": [stock]}}
    v = rk.var_es(groups, {"X": 0.30}, np.array([[1.0]]), ["X"], TODAY, 0.0, "bsm", 10, 40000, 1)
    lv = v["levels"]["99%"]
    assert lv["var_mc"] == pytest.approx(lv["var_delta_normal"], rel=0.08)
    assert lv["es_mc"] > lv["var_mc"]
    rows = rk.correlated_stress(groups, {"X": 1.5}, TODAY, 0.0, "bsm", [-0.10], [0.0])
    assert rows[0]["cells"][0]["pnl"] == pytest.approx(-0.15 * 50 * 1000)
    tot, _ = rk.historical_scenario_pnl(groups, TODAY, 0.0, "bsm", {"X": -0.2}, 0.5)
    assert tot == pytest.approx(-0.2 * 50000)
    bw = rk.beta_weighted_delta({"X": 1000}, {"X": 50.0}, {"X": 1.5}, 500.0)
    assert bw["benchmark_equivalent_shares"] == pytest.approx(150.0)


def test_risk_limits_pre_trade_and_status():
    db, svc, acct = _acct_env()
    acct.settings = {**acct.settings, "risk_limits": {"enabled": True, "max_loss_per_underlying_pct": 0.05}}
    with pytest.raises(OrderRejected) as e:
        svc.submit_order(acct, [opt("put", "sell", 95)])            # CSP worst loss ~ $9,300 = 9% of equity
    assert any(v["code"] == "risk_limit_max_loss_per_underlying_pct" for v in e.value.details["violations"])
    svc.submit_order(acct, [opt("put", "sell", 95), opt("put", "buy", 90)])  # spread worst loss ~ $400 -> ok
    pf = svc.portfolio(acct)
    st = pf["risk_limits"]
    assert st["enabled"] and not any(r["breach"] for r in st["rows"])
    rows = evaluate({"margin_utilization": 0.9, "max_concentration": 0.2, "max_underlying_loss_pct": 0.1,
                     "dollar_delta_pct": 0.1, "vega_pct": 0.001, "short_contracts": 3},
                    {"max_margin_utilization": 0.8, "max_short_option_contracts": 2})
    assert {r["key"] for r in rows if r["breach"]} == {"max_margin_utilization", "max_short_option_contracts"}


# ------------------------------------------------ regime switching & IV -----
def test_regime_switching_stationary_frequencies_and_reproducibility():
    p = preset("markov_switching")
    c = {"assets": [{"symbol": "X", "spot": 100.0, "base_vol": 0.2, "iv0": 0.2}], "segments": p["segments"],
         "shocks": [], "days": 1000, "seed": 4, "model": "regime_switching", "markov": p["markov"],
         "iv_dynamics": p["iv_dynamics"]}
    res = simulate(c, range(300), TODAY)
    freq = np.bincount(res["states"][:, 200:].ravel(), minlength=3) / res["states"][:, 200:].size
    assert np.allclose(freq, stationary(p["markov"]["transition"]), atol=0.03)
    assert np.array_equal(simulate(c, [7], TODAY)["spot"][0], res["spot"][7])
    lr = np.diff(np.log(res["spot"][:, :, 0]), axis=1)
    st = res["states"]
    assert lr[st == 2].std() > 2 * lr[st == 0].std()      # stress state is much more volatile


def test_sticky_moneyness_iv_dynamics():
    put = Leg(kind="option", option_type="put", side="buy", quantity=1, strike=90,
              expiration=TODAY + timedelta(days=30), iv=0.25, symbol="X")
    S0, T = 100.0, 30 / 365
    same = leg_sigma(put, np.array([0.2]), 0.2, np.array([95.0]), S0, T, T, None)
    assert same[0] == pytest.approx(0.25)                                  # parallel: no level change, no IV change
    sticky = leg_sigma(put, np.array([0.2]), 0.2, np.array([95.0]), S0, T, T,
                       {"mode": "sticky_moneyness", "skew": 0.1, "term_beta": 0.0})
    assert sticky[0] < 0.25           # put moves toward ATM as spot falls -> lower point on the put skew
    up = leg_sigma(put, np.array([0.2]), 0.2, np.array([105.0]), S0, T, T,
                   {"mode": "sticky_moneyness", "skew": 0.1, "term_beta": 0.0})
    assert up[0] > 0.25               # put further OTM -> higher skew IV
    short = leg_sigma(put, np.array([0.3]), 0.2, np.array([100.0]), S0, 7 / 365, 7 / 365,
                      {"mode": "sticky_moneyness", "skew": 0.0, "term_beta": 0.5})
    assert short[0] == pytest.approx(0.25 + 0.1 * math.sqrt(30 / 7))     # short-dated IV moves more
