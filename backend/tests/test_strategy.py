"""Strategy analytics, margin and template tests (hand-computed reference cases)."""
import math
from datetime import date, timedelta

import numpy as np
import pytest
from scipy.special import ndtr

from app.pricing import bsm_price
from app.strategy.analytics import analyze, expiry_payoff, probability_of_profit
from app.strategy.legs import Leg, entry_cost, position_greeks
from app.strategy.margin import naked_call_requirement, naked_put_requirement, strategy_requirement
from app.strategy.templates import TEMPLATES, build

TODAY = date(2026, 1, 5)
EXP = TODAY + timedelta(days=30)
EXP2 = TODAY + timedelta(days=60)


def opt(t, side, K, px, qty=1, exp=EXP, iv=0.25):
    return Leg(kind="option", option_type=t, side=side, quantity=qty, strike=K, expiration=exp,
               entry_price=px, iv=iv, symbol="XYZ")


def stock(px, qty=100):
    return Leg(kind="stock", side="buy", quantity=qty, entry_price=px, symbol="XYZ")


def A(legs, S0=100.0, **kw):
    return analyze(legs, S0, TODAY, 0.04, 0.0, **kw)


# --------------------------------------------------------- payoffs ------
def test_long_call():
    a = A([opt("call", "buy", 100, 5)])
    assert a["unlimited_profit"] and a["max_profit"] is None
    assert a["max_loss"] == pytest.approx(-500)
    assert a["breakevens"] == [105]
    assert a["net_premium"] == 500 and a["net_premium_type"] == "debit"


def test_bull_call_spread():
    a = A([opt("call", "buy", 100, 6), opt("call", "sell", 110, 2)])
    assert a["max_profit"] == pytest.approx(600)
    assert a["max_loss"] == pytest.approx(-400)
    assert a["breakevens"] == [104]
    assert a["reward_to_risk"] == pytest.approx(1.5)
    assert not a["unlimited_profit"] and not a["unlimited_loss"]


def test_iron_condor():
    legs = [opt("put", "buy", 90, 1), opt("put", "sell", 95, 2), opt("call", "sell", 105, 2),
            opt("call", "buy", 110, 1)]
    a = A(legs)
    assert a["net_premium"] == pytest.approx(-200)
    assert a["max_profit"] == pytest.approx(200)
    assert a["max_loss"] == pytest.approx(-300)
    assert a["breakevens"] == [93, 107]


def test_short_straddle_unlimited_loss():
    a = A([opt("call", "sell", 100, 5), opt("put", "sell", 100, 5)])
    assert a["unlimited_loss"] and a["max_loss"] is None
    assert a["max_profit"] == pytest.approx(1000)
    assert a["breakevens"] == [90, 110]


def test_covered_call():
    a = A([stock(100), opt("call", "sell", 105, 2)])
    assert a["max_profit"] == pytest.approx(700)
    assert a["max_loss"] == pytest.approx(-9800)
    assert a["breakevens"] == [98]


def test_short_put_and_ratio_spread():
    a = A([opt("put", "sell", 100, 3)])
    assert a["max_profit"] == pytest.approx(300) and a["max_loss"] == pytest.approx(-9700)
    assert a["breakevens"] == [97]
    r = A([opt("call", "buy", 100, 5), opt("call", "sell", 110, 2, qty=2)])
    assert r["unlimited_loss"]
    assert r["max_profit"] == pytest.approx((10 - 1) * 100)  # debit 1, peak at 110
    assert r["breakevens"] == [101, 119]


def test_butterfly():
    a = A([opt("call", "buy", 95, 7), opt("call", "sell", 100, 4, qty=2), opt("call", "buy", 105, 2)])
    debit = 7 - 8 + 2
    assert a["max_profit"] == pytest.approx((5 - debit) * 100)
    assert a["max_loss"] == pytest.approx(-debit * 100)
    assert a["breakevens"] == [95 + debit, 105 - debit]


def test_fees_reduce_pnl():
    a = A([opt("call", "buy", 100, 6), opt("call", "sell", 110, 2)], fees=2.6)
    assert a["max_profit"] == pytest.approx(600 - 2.6)
    assert a["max_loss"] == pytest.approx(-402.6)


def test_calendar_uses_model_front_expiry():
    S0, r = 100.0, 0.04
    front = opt("call", "sell", 100, 0, exp=EXP, iv=0.25)
    back = opt("call", "buy", 100, 0, exp=EXP2, iv=0.25)
    front.entry_price = float(bsm_price(S0, 100, 30 / 365, r, 0, 0.25, True))
    back.entry_price = float(bsm_price(S0, 100, 60 / 365, r, 0, 0.25, True))
    a = A([front, back], model="bsm")
    debit = (back.entry_price - front.entry_price) * 100
    assert a["method"] == "model_front_expiry"
    assert not a["unlimited_loss"] and not a["unlimited_profit"]
    assert a["max_loss"] >= -debit - 1e-6          # can never lose more than the debit
    assert a["max_loss"] == pytest.approx(-debit, rel=0.02)  # far from strike back leg ~ 0
    assert a["max_profit"] > 0
    assert len(a["breakevens"]) == 2


# ------------------------------------------------------------ POP -------
def test_pop_long_call_matches_closed_form():
    r, sig, T = 0.04, 0.3, 30 / 365
    leg = opt("call", "buy", 100, 4, iv=sig)
    pop, _, _ = probability_of_profit([leg], 100, TODAY, r, 0.0, sig)
    # P(S_T > 104) under risk-neutral lognormal
    d2 = (math.log(100 / 104) + (r - 0.5 * sig ** 2) * T) / (sig * math.sqrt(T))
    assert pop == pytest.approx(float(ndtr(d2)), abs=1e-10)


def test_pop_iron_condor_matches_monte_carlo():
    legs = [opt("put", "buy", 90, 1), opt("put", "sell", 95, 2), opt("call", "sell", 105, 2),
            opt("call", "buy", 110, 1)]
    r, sig, T = 0.04, 0.22, 30 / 365
    pop, ev, _ = probability_of_profit(legs, 100, TODAY, r, 0.0, sig)
    rng = np.random.default_rng(7)
    ST = 100 * np.exp((r - 0.5 * sig ** 2) * T + sig * math.sqrt(T) * rng.standard_normal(2_000_000))
    pnl = expiry_payoff(legs, ST)
    assert pop == pytest.approx((pnl > 0).mean(), abs=1.5e-3)
    assert ev == pytest.approx(pnl.mean(), abs=0.6)


def test_expected_pnl_fair_priced_call_is_carry():
    # Fairly priced (BSM, same vol) long call: E_Q[payoff] = C e^{rT}, so E[P&L] = C (e^{rT} - 1)
    r, sig, T = 0.05, 0.25, 30 / 365
    C = float(bsm_price(100, 100, T, r, 0, sig, True))
    _, ev, _ = probability_of_profit([opt("call", "buy", 100, C, iv=sig)], 100, TODAY, r, 0.0, sig)
    assert ev == pytest.approx(100 * C * (math.exp(r * T) - 1), abs=0.02)


def test_pop_real_world_drift_raises_bullish_pop():
    leg = [opt("call", "buy", 100, 4)]
    p_rn, _, _ = probability_of_profit(leg, 100, TODAY, 0.04, 0, 0.25)
    p_bull, _, _ = probability_of_profit(leg, 100, TODAY, 0.04, 0, 0.25, mu=0.40)
    assert p_bull > p_rn


def test_position_greeks_scale_with_units():
    g1 = position_greeks([opt("call", "buy", 100, 4)], 100, TODAY, 0.04, 0, "bsm")
    g2 = position_greeks([opt("call", "sell", 100, 4, qty=3)], 100, TODAY, 0.04, 0, "bsm")
    for k in g1:
        assert g2[k] == pytest.approx(-3 * g1[k])
    assert 40 < g1["delta"] < 60
    assert position_greeks([stock(100)], 100, TODAY, 0.04, 0)["delta"] == 100


# --------------------------------------------------------- margin -------
def test_naked_formulas():
    # Short 90 put @1.00, S=100: max(20 - 10, 9) + 1 = 11 -> $1,100
    assert naked_put_requirement(100, 90, 1.0, 1) == pytest.approx(1100)
    # Short 110 call @1.50, S=100: max(20 - 10, 10) + 1.5 = 11.5 -> $1,150
    assert naked_call_requirement(100, 110, 1.5, 1) == pytest.approx(1150)
    # Deep OTM floor: short 50 put @0.05, S=100: max(20-50, 5) + 0.05 = 5.05
    assert naked_put_requirement(100, 50, 0.05, 2) == pytest.approx(1010)
    # CBOE-style: short 80 call @2 with S=79: 20%*79 - 1 = 14.80 + 2 = 16.80 -> $1,680
    assert naked_call_requirement(79, 80, 2.0, 1) == pytest.approx(1680)


def test_margin_classifications():
    S = 100
    assert strategy_requirement([opt("call", "buy", 100, 5)], S)["requirement"] == 0
    csp = strategy_requirement([opt("put", "sell", 90, 1)], S)
    assert csp["requirement"] == 9000 and csp["items"][0]["type"] == "cash_secured_put"
    reg = strategy_requirement([opt("put", "sell", 90, 1)], S, short_put_mode="reg_t")
    assert reg["requirement"] == pytest.approx(1100)
    bps = strategy_requirement([opt("put", "sell", 95, 2), opt("put", "buy", 90, 1)], S)
    assert bps["requirement"] == 500
    ic = strategy_requirement([opt("put", "buy", 90, 1), opt("put", "sell", 95, 2),
                               opt("call", "sell", 105, 2), opt("call", "buy", 110, 1)], S)
    assert ic["requirement"] == 500 and ic["method"] == "expiration_worst_case"
    cc = strategy_requirement([stock(100), opt("call", "sell", 105, 2)], S)
    assert cc["requirement"] == 0 and cc["items"][0]["type"] == "covered_call"
    cal = strategy_requirement([opt("call", "sell", 100, 3), opt("call", "buy", 100, 5, exp=EXP2)], S)
    assert cal["requirement"] == 0
    # Long expiring BEFORE the short does not cover it
    bad = strategy_requirement([opt("call", "sell", 100, 3, exp=EXP2), opt("call", "buy", 100, 2, exp=EXP)], S)
    assert bad["naked_calls"]
    ratio = strategy_requirement([opt("call", "buy", 100, 5), opt("call", "sell", 110, 2, qty=2)], S)
    assert ratio["naked_calls"]
    assert ratio["requirement"] == pytest.approx(naked_call_requirement(100, 110, 2, 1))


# ------------------------------------------------------- templates ------
@pytest.mark.parametrize("tid", list(TEMPLATES))
def test_every_template_builds_and_analyses(tid):
    legs = build(tid, 500.0, [EXP, EXP2], symbol="QQQ")
    for l in legs:
        if l.kind == "option":
            l.iv = 0.2
            l.entry_price = float(bsm_price(500, l.strike, (l.expiration - TODAY).days / 365, 0.04, 0, 0.2, l.is_call))
    a = analyze(legs, 500.0, TODAY, 0.04, 0.0)
    assert "max_profit" in a and 0 <= a["probability_of_profit"] <= 1


def test_iron_condor_template_strike_order_and_listed_strikes():
    listed = [480, 490, 500, 510, 520, 530]
    legs = build("iron_condor", 500, [EXP], strikes_for=lambda e: listed, width=2.5, distance=5)
    ks = [l.strike for l in legs]
    assert ks[0] < ks[1] < ks[2] < ks[3], ks          # collisions pushed outwards
    assert all(k in listed for k in ks)


def test_bull_call_spread_template_distinct_strikes_with_coarse_chain():
    legs = build("bull_call_spread", 101, [EXP], strikes_for=lambda e: [95, 100, 105], width=1)
    assert legs[0].strike == 100 and legs[1].strike == 105
