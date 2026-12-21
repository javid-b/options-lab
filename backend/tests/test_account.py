"""Virtual account engine tests: execution, costs, margin checks, closing,
rolling, exercise/assignment and the accounting identity."""
from conftest import fresh_engine
import copy
from datetime import date, timedelta

import pytest

from app.config import DEFAULT_SETTINGS
from app.db import Trade, init_db, make_engine
from app.portfolio.account import AccountService, OrderRejected
from app.portfolio.context import SimulationContext, modeled_quote
from app.strategy.legs import Leg

TODAY = date(2026, 1, 5)
EXP = TODAY + timedelta(days=30)
EXP2 = TODAY + timedelta(days=60)


@pytest.fixture
def env():
    Session = init_db(fresh_engine())
    db = Session()
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    state = {"XYZ": {"spot": 100.0, "iv_shift": 0.0, "base_iv": 0.25, "div": 0.0}}
    clock = {"today": TODAY}
    ctx_holder = {}

    def ctx_for(account):
        c = SimulationContext(state, clock["today"], 0.04, "baw", settings["execution"])
        ctx_holder["ctx"] = c
        return c

    svc = AccountService(db, settings, ctx_for)
    acct = svc.create_account("test", 100000, kind="simulation", clock=TODAY)
    return {"db": db, "svc": svc, "acct": acct, "state": state, "settings": settings, "clock": clock}


def opt(t, side, K, qty=1, exp=EXP, iv=0.25):
    return Leg(kind="option", option_type=t, side=side, quantity=qty, strike=K, expiration=exp, iv=iv, symbol="XYZ")


def identity(env):
    pf = env["svc"].portfolio(env["acct"])
    a = pf["account"]
    assert a["identity_check"] < 1e-6, a
    return pf


def test_modeled_quote_rounding():
    bid, ask = modeled_quote(2.003, 0.03, 0.01)
    assert bid == 1.97 and ask == 2.04
    assert modeled_quote(0.004, 0.03, 0.01) == (0.0, 0.02)


def test_buy_call_cash_costs_and_identity(env):
    svc, acct = env["svc"], env["acct"]
    pv = svc.preview_order(acct, [opt("call", "buy", 100)])
    fill = pv["fills"][0]
    assert fill["price"] == fill["ask"]  # natural fill model: buy at ask
    res = svc.submit_order(acct, [opt("call", "buy", 100)], name="LC")
    expected_cash = 100000 - fill["ask"] * 100 - 0.65 - 0.03
    assert acct.cash == pytest.approx(expected_cash)
    t = env["db"].get(Trade, res["trade_ids"][0])
    assert t.action == "BTO" and t.data_quality == "simulated" and t.commission == 0.65
    pf = identity(env)
    # Marked at mid immediately -> unrealized loss = half spread x 100
    assert pf["account"]["unrealized_pnl"] == pytest.approx((fill["mid"] - fill["ask"]) * 100)


def test_mid_slippage_fill(env):
    env["settings"]["execution"]["fill_model"] = "mid_slippage"
    env["settings"]["execution"]["slippage_pct_of_half_spread"] = 0.5
    pv = env["svc"].preview_order(env["acct"], [opt("put", "buy", 95)])
    f = pv["fills"][0]
    half = (f["ask"] - f["bid"]) / 2
    assert f["mid"] <= f["price"] <= f["ask"]  # between mid and ask (rounded up to the tick)


def test_insufficient_buying_power(env):
    svc = env["svc"]
    small = svc.create_account("small", 1000, kind="simulation", clock=TODAY)
    with pytest.raises(OrderRejected) as e:
        svc.submit_order(small, [opt("put", "sell", 95)])  # CSP needs $9,500
    assert any(v["code"] == "insufficient_buying_power" for v in e.value.details["violations"])


def test_naked_call_rules(env):
    svc, acct = env["svc"], env["acct"]
    with pytest.raises(OrderRejected) as e:
        svc.submit_order(acct, [opt("call", "sell", 110)], acknowledge_unlimited=True)
    assert e.value.details["violations"][0]["code"] == "naked_call_not_permitted"
    acct.settings = {**acct.settings, "allow_naked_calls": True}
    with pytest.raises(OrderRejected) as e2:
        svc.submit_order(acct, [opt("call", "sell", 110)])
    assert e2.value.details["violations"][0]["code"] == "unlimited_loss_not_acknowledged"
    svc.submit_order(acct, [opt("call", "sell", 110)], acknowledge_unlimited=True)
    pf = identity(env)
    assert pf["account"]["max_potential_loss_unlimited"] is True


def test_override_requires_account_permission(env):
    svc, acct = env["svc"], env["acct"]
    with pytest.raises(OrderRejected):
        svc.submit_order(acct, [opt("call", "sell", 110)], acknowledge_unlimited=True, override=True)
    acct.settings = {**acct.settings, "allow_constraint_override": True}
    res = svc.submit_order(acct, [opt("call", "sell", 110)], acknowledge_unlimited=True, override=True)
    assert res["preview"]["override_used"]


def test_cash_secured_put_reserves_strike(env):
    svc, acct = env["svc"], env["acct"]
    svc.submit_order(acct, [opt("put", "sell", 95)])
    pf = identity(env)
    assert pf["account"]["cash_reserved"] == pytest.approx(9500)
    assert pf["account"]["buying_power"] == pytest.approx(acct.cash - 9500)
    assert pf["account"]["max_potential_loss"] < -9000


def test_close_leg_realized_pnl(env):
    svc, acct, state = env["svc"], env["acct"], env["state"]
    res = svc.submit_order(acct, [opt("call", "buy", 100, qty=2)])
    leg_id = env["db"].get(Trade, res["trade_ids"][0]).leg_id
    entry = res["preview"]["fills"][0]["price"]
    state["XYZ"]["spot"] = 108.0
    t = svc.close_leg(acct, leg_id, 1)
    assert t.action == "STC"
    assert t.realized_pnl == pytest.approx((t.price - entry) * 100 - 0.68)
    identity(env)
    svc.close_leg(acct, leg_id)
    pf = identity(env)
    assert pf["strategies"] == []


def test_cannot_strand_naked_short_call(env):
    svc, acct = env["svc"], env["acct"]
    res = svc.submit_order(acct, [opt("call", "buy", 100), opt("call", "sell", 105)])
    long_leg = env["db"].get(Trade, res["trade_ids"][0]).leg_id
    with pytest.raises(OrderRejected):
        svc.close_leg(acct, long_leg)
    svc.close_strategy(acct, res["strategy_id"])  # shorts closed first -> allowed
    identity(env)


def test_expiration_exercise_assignment_and_worthless(env):
    svc, acct, state, db = env["svc"], env["acct"], env["state"], env["db"]
    acct.settings = {**acct.settings, "allow_naked_calls": True}
    r1 = svc.submit_order(acct, [opt("call", "buy", 95)], name="long call ITM")
    r2 = svc.submit_order(acct, [Leg(kind="stock", side="buy", quantity=100, symbol="XYZ"),
                                 opt("call", "sell", 102)], name="covered call")
    r3 = svc.submit_order(acct, [opt("put", "sell", 106)], name="short put ITM")
    r4 = svc.submit_order(acct, [opt("put", "buy", 90)], name="long put OTM")
    cash_before = acct.cash
    env["clock"]["today"] = EXP
    acct.clock_date = EXP
    state["XYZ"]["spot"] = 104.0
    ev = svc.process_expirations(acct, EXP, lambda s, d: 104.0)
    kinds = sorted(e["event"] for e in ev)
    assert kinds == ["assigned", "assigned", "exercised", "expired"]
    # every settlement event identifies the contract (shown in session event lists)
    desc = sorted((e["event"], e["side"], e["option_type"], e["strike"], e["quantity"], e["symbol"]) for e in ev)
    assert desc == [("assigned", "sell", "call", 102, 1, "XYZ"), ("assigned", "sell", "put", 106, 1, "XYZ"),
                    ("exercised", "buy", "call", 95, 1, "XYZ"), ("expired", "buy", "put", 90, 1, "XYZ")]
    # Cash: +100 sh at 95 (-9500), covered call delivers 100 sh at 102 (+10200), put assigned buys at 106 (-10600)
    assert acct.cash == pytest.approx(cash_before - 9500 + 10200 - 10600)
    pf = identity(env)
    names = {s["name"]: s for s in pf["strategies"]}
    assert "covered call" not in names           # shares delivered -> strategy closed
    assert names["long call ITM"]["legs"][0]["kind"] == "stock"
    assert names["long call ITM"]["legs"][0]["quantity"] == 100
    assert names["short put ITM"]["legs"][0]["side"] == "buy"
    assert "long put OTM" not in names
    # Long put expired worthless: realized = -premium - costs
    t4 = db.get(Trade, r4["trade_ids"][0])
    exp_trade = db.query(Trade).filter(Trade.leg_id == t4.leg_id, Trade.action == "EXPIRE").one()
    assert exp_trade.realized_pnl == pytest.approx(-t4.price * 100)


def test_close_at_intrinsic_policy(env):
    env["settings"]["execution"]["exercise_policy"] = "close_at_intrinsic"
    svc, acct = env["svc"], env["acct"]
    svc.submit_order(acct, [opt("call", "buy", 95)])
    acct.clock_date = EXP
    env["clock"]["today"] = EXP
    ev = svc.process_expirations(acct, EXP, lambda s, d: 101.0)
    assert ev[0]["event"] == "closed_at_intrinsic" and ev[0]["strike"] == 95 and ev[0]["side"] == "buy"
    pf = identity(env)
    assert pf["strategies"] == []


def test_roll_leg_keeps_strategy(env):
    svc, acct, db = env["svc"], env["acct"], env["db"]
    res = svc.submit_order(acct, [opt("put", "sell", 95)])
    leg_id = db.get(Trade, res["trade_ids"][0]).leg_id
    out = svc.roll_leg(acct, leg_id, EXP2, 93)
    assert out["strategy_id"] == res["strategy_id"]
    pf = identity(env)
    legs = pf["strategies"][0]["legs"]
    assert len(legs) == 1 and legs[0]["strike"] == 93 and legs[0]["expiration"] == EXP2.isoformat()


def test_portfolio_greeks_and_exposures(env):
    svc, acct = env["svc"], env["acct"]
    svc.submit_order(acct, [opt("call", "buy", 100, qty=3)])
    pf = identity(env)
    d = pf["greeks"]["delta"]
    assert 120 < d < 200  # ~0.5 delta x 300 share-equivalents
    assert pf["exposure"]["by_type"]["call"] == 3
    assert pf["exposure"]["by_underlying"]["XYZ"]["strategies"] == 1
