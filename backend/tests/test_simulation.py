"""Simulation engine tests: calendar, path statistics, jump-diffusion reference
price, reproducibility, Monte Carlo consistency and fast-forward sessions."""
from conftest import fresh_engine
import copy
import math
from datetime import date, timedelta

import numpy as np
import pytest
from scipy.special import factorial

from app.config import DEFAULT_SETTINGS
from app.db import init_db, make_engine
from app.pricing import bsm_price
from app.portfolio.account import AccountService
from app.simulation import montecarlo
from app.simulation.calendar import is_trading_day, trading_days_between, us_market_holidays
from app.simulation.paths import DT, simulate, single_path
from app.simulation.regimes import list_presets, preset, seg
from app.simulation.session import SessionManager, session_context
from app.strategy.analytics import probability_of_profit
from app.strategy.legs import Leg

START = date(2026, 1, 5)


def cfg(segments, assets=None, **kw):
    c = {"assets": assets or [{"symbol": "XYZ", "spot": 100.0, "base_vol": 0.2, "iv0": 0.2}],
         "segments": segments, "shocks": [], "seed": 11, "days": 63, "correlation": 0.0}
    c.update(kw)
    return c


# ------------------------------------------------------------ calendar ---
def test_2026_holidays():
    h = us_market_holidays(2026)
    expected = {date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25),
                date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25)}
    assert h == expected
    assert not is_trading_day(date(2026, 4, 3)) and is_trading_day(date(2026, 4, 2))
    assert trading_days_between(date(2026, 1, 2), date(2026, 1, 9)) == 5


# ----------------------------------------------------------- GBM stats ---
def test_gbm_moments():
    c = cfg([seg(mu=0.10, vol_mult=1.0)], days=252)
    res = simulate(c, range(20000), START)
    ST = res["spot"][:, -1, 0]
    T = 252 * DT
    assert ST.mean() == pytest.approx(100 * math.exp(0.10 * T), rel=0.006)
    lr = np.log(ST / 100)
    assert lr.std() == pytest.approx(0.2 * math.sqrt(T), rel=0.02)


def test_reproducible_per_path_and_extension_stable():
    c = cfg([seg(mu=0.05)], days=40)
    a = simulate(c, range(10), START)["spot"][5]
    b = simulate(c, range(1000), START)["spot"][5]
    assert np.array_equal(a, b)                 # path 5 independent of run size
    c2 = dict(c, days=80)
    longer = simulate(c2, [5], START)["spot"][0]
    assert np.allclose(longer[:41], a)          # extending horizon keeps earlier days
    other_seed = simulate(dict(c, seed=12), [5], START)["spot"][0]
    assert not np.allclose(other_seed, a)


def test_correlation_between_assets():
    assets = [{"symbol": "A", "spot": 100, "base_vol": 0.2}, {"symbol": "B", "spot": 50, "base_vol": 0.3}]
    res = simulate(cfg([seg()], assets=assets, correlation=0.6, days=50), range(4000), START)
    r = np.diff(np.log(res["spot"]), axis=1)
    rho = np.corrcoef(r[:, :, 0].ravel(), r[:, :, 1].ravel())[0, 1]
    assert rho == pytest.approx(0.6, abs=0.02)


def test_merton_jump_diffusion_matches_closed_form():
    # Risk-neutral (mu = r) jump diffusion: MC price of a European call vs Merton (1976) series.
    r, sig, lam, m, s, T_days = 0.03, 0.2, 2.0, -0.08, 0.10, 126
    c = cfg([seg(mu=r, jump_intensity=lam, jump_mean=m, jump_std=s)], days=T_days)
    ST = simulate(c, range(60000), START)["spot"][:, -1, 0]
    T = T_days * DT
    K = 100
    mc = math.exp(-r * T) * np.maximum(ST - K, 0).mean()
    se = math.exp(-r * T) * np.maximum(ST - K, 0).std() / math.sqrt(len(ST))
    kbar = math.exp(m + 0.5 * s * s) - 1
    lam_p = lam * (1 + kbar)
    ref = 0.0
    for k in range(40):
        rk = r - lam * kbar + k * math.log(1 + kbar) / T
        vk = math.sqrt(sig ** 2 + k * s * s / T)
        w = math.exp(-lam_p * T) * (lam_p * T) ** k / factorial(k)
        ref += w * float(bsm_price(100, K, T, rk, 0, vk, True))
    # Daily Bernoulli jumps approximate Poisson: allow 4 standard errors + 0.5% model tolerance
    assert abs(mc - ref) < 4 * se + 0.005 * ref, (mc, ref, se)


def test_shock_and_mean_reversion():
    tiny = [{"symbol": "XYZ", "spot": 100.0, "base_vol": 1e-6, "iv0": 0.2}]
    c = cfg([seg(mu=0.0)], assets=tiny, shocks=[{"day": 3, "price_pct": -0.10, "iv_pts": 0.15}], days=10,
            iv_dynamics={"vol_of_vol": 0.0, "kappa": 0.0})
    res = simulate(c, [0], START)
    assert res["spot"][0, 2, 0] == pytest.approx(100, rel=1e-4)
    assert res["spot"][0, 3, 0] == pytest.approx(90, rel=1e-4)
    assert res["iv"][0, 3, 0] == pytest.approx(0.35, abs=1e-9)
    gbm = simulate(cfg([seg(mu=0)], days=126), range(3000), START)["spot"][:, -1, 0]
    mr = simulate(cfg([seg(mu=0, mean_reversion=8.0)], days=126), range(3000), START)["spot"][:, -1, 0]
    assert np.log(mr).std() < 0.75 * np.log(gbm).std()


def test_iv_mean_reverts_to_regime_target_and_spot_vol_correlation():
    c = cfg([seg(iv_mult=0.5)], days=252, iv_dynamics={"kappa": 10.0, "vol_of_vol": 0.0})
    iv = simulate(c, [0], START)["iv"][0, :, 0]
    assert iv[-1] == pytest.approx(0.10, abs=1e-3)   # 0.2 x 0.5
    res = simulate(cfg([seg()], days=60), range(3000), START)
    dS = np.diff(np.log(res["spot"][:, :, 0]), axis=1).ravel()
    dX = np.diff(res["iv"][:, :, 0], axis=1).ravel()
    assert np.corrcoef(dS, dX)[0, 1] < -0.5


def test_heston_variance_mean_reverts():
    c = cfg([seg(vol_mult=1.5)], model="heston", heston={"kappa": 4.0, "xi": 0.3, "rho": -0.7}, days=252)
    res = simulate(c, range(4000), START)
    iv_end = res["iv"][:, -1, 0]
    # IV level tracks sqrt(v); long-run variance = (0.2 x 1.5)^2 -> E[v] ~ 0.09 after 1y with kappa=4
    assert (iv_end ** 2).mean() == pytest.approx(0.09 - (0.09 - 0.04) * math.exp(-4), rel=0.08)


def test_all_presets_simulate():
    for p in list_presets():
        c = cfg(p["segments"], shocks=p["shocks"], iv_dynamics=p["iv_dynamics"], days=40)
        res = simulate(c, range(50), START)
        assert np.isfinite(res["spot"]).all() and (res["spot"] > 0).all()
    crash = preset("sudden_crash")
    c = cfg(crash["segments"], shocks=crash["shocks"], iv_dynamics=crash["iv_dynamics"], days=30)
    assert np.median(simulate(c, range(500), START)["spot"][:, 5, 0]) < 92


# ---------------------------------------------------------- Monte Carlo --
def test_mc_matches_analytic_pop_and_expected_value():
    exp = START + timedelta(days=45)
    T_cal = 45 / 365
    C = float(bsm_price(100, 105, T_cal, 0.04, 0, 0.2, True))
    leg = Leg(kind="option", option_type="call", side="buy", quantity=1, strike=105, expiration=exp,
              entry_price=C, iv=0.2, symbol="XYZ")
    c = cfg([seg(mu=0.04)])
    out = montecarlo.run([leg], c, START, 0.04, "bsm", n_paths=20000, capital=100000)
    st = out["stats"]
    # MC horizon is measured in trading days (dt=1/252); analytic check uses the same time
    T_trd = out["trading_days"] * DT
    ln_be = math.log((105 + C) / 100)
    d2 = (-ln_be + (0.04 - 0.02) * T_trd) / (0.2 * math.sqrt(T_trd))
    from scipy.special import ndtr
    assert st["probability_of_profit"] == pytest.approx(float(ndtr(d2)), abs=4 * st["pop_std_error"] + 0.003)
    assert st["worst"] == pytest.approx(-C * 100, abs=1e-6)       # can only lose the premium
    assert len(out["histograms"]["pnl"]["counts"]) == 50
    assert out["leg_contribution"][0]["mean_pnl"] == pytest.approx(st["mean_pnl"])


def test_mc_reproducible_and_expired_legs_locked():
    e1, e2 = START + timedelta(days=20), START + timedelta(days=50)
    legs = [Leg(kind="option", option_type="call", side="sell", quantity=1, strike=100, expiration=e1,
                entry_price=2.0, iv=0.2, symbol="XYZ"),
            Leg(kind="option", option_type="call", side="buy", quantity=1, strike=100, expiration=e2,
                entry_price=3.2, iv=0.2, symbol="XYZ")]
    c = cfg([seg()])
    a = montecarlo.run(legs, c, START, 0.04, horizon=e2, n_paths=500)
    b = montecarlo.run(legs, c, START, 0.04, horizon=e2, n_paths=500)
    assert a["stats"] == b["stats"]
    assert a["samples"][3]["spot"] == b["samples"][3]["spot"]
    assert 0 <= a["stats"]["max_drawdown_mean"] <= 1


# ------------------------------------------------------------- sessions --
def test_session_fast_forward_and_expiration():
    Session = init_db(fresh_engine())
    db = Session()
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    holder = {}

    def make_svc():
        return AccountService(db, settings, lambda a: session_context(holder["sess"], settings))

    mgr = SessionManager(db, settings, make_svc)
    c = cfg(preset("gradual_bull")["segments"], days=30)
    c["rate"] = 0.04
    sess = mgr.create("test", c, seed=7, path_index=3, start=START, starting_capital=50000)
    holder["sess"] = sess
    svc = make_svc()
    acct = mgr.account(sess)
    exp = START + timedelta(days=14)
    svc.submit_order(acct, [Leg(kind="option", option_type="call", side="buy", quantity=2, strike=100,
                                expiration=exp, iv=0.2, symbol="XYZ")])
    r1 = mgr.step(sess, 1)
    assert r1["steps"][0]["day"] == 1 and acct.clock_date == date.fromisoformat(sess.path["dates"][1])
    # Option value is repriced from the path, not drifted arbitrarily
    st = svc.portfolio(acct, session_context(sess, settings))
    leg = st["strategies"][0]["legs"][0]
    ctx = session_context(sess, settings)
    assert leg["mark"] == pytest.approx(ctx.theoretical("XYZ", "call", 100, exp, 0.2 + ctx.iv_shift("XYZ")), abs=1e-9)
    k = mgr.next_expiration_index(sess)
    mgr.step(sess, k - sess.day_index)
    pf = svc.portfolio(acct, session_context(sess, settings))
    assert all(l["kind"] != "option" for s in pf["strategies"] for l in s["legs"])  # settled
    assert pf["account"]["identity_check"] < 1e-6
    # Same seed + path index reproduces the same market
    sess2 = mgr.create("again", c, seed=7, path_index=3, start=START, starting_capital=50000)
    assert sess2.path["spot"] == sess.path["spot"]
    assert sess.path["spot"]["XYZ"] == single_path(dict(c, seed=7), 3, START)["spot"]["XYZ"]
    mgr.extend(sess, 20)
    assert len(sess.path["dates"]) == 51
