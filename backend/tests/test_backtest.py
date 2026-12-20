"""Backtest engine tests: analytic reference trades, costs, sizing, exposure,
covered-call payoff, filters, cash interest, metrics vs hand calculation,
no-look-ahead and optimiser/walk-forward structure."""
import math
from datetime import date, timedelta

import numpy as np
import pytest

from app.backtest.data import Series, build_series, iv_rank, realized_vol
from app.backtest.engine import BTConfig, expirations_between, run_backtest, strike_grid
from app.backtest.metrics import drawdown_series, sharpe, sortino, summarize, trade_stats
from app.backtest.optimize import apply_params, combos, optimize, walk_forward
from app.backtest.rules import normalize_rule, template
from app.pricing import bsm_greeks, bsm_price
from app.simulation.calendar import is_trading_day

START = date(2025, 1, 2)


def tdays(start, end):
    out, d = [], start
    while d <= end:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def series_from(closes, dates, iv=0.2, r=0.0):
    return Series(list(dates), np.asarray(closes, float), np.full(len(dates), iv), np.full(len(dates), r),
                  {"iv": "test", "rate": "test"})


ZERO = dict(capital=100000, model="bsm", skew=0.0, spread_pct=0.0, min_spread=0.0, commission_per_contract=0.0,
            fee_per_contract=0.0, cash_interest=False)


def put_rule(**kw):
    r = {"symbol": "XYZ", "legs": [{"option_type": "put", "side": "sell",
                                    "select": {"method": "delta", "target": 0.25, "min": 0.20, "max": 0.30}}],
         "dte": {"target": 30, "min": 20, "max": 45}, "entry": {"frequency": "monthly", "max_open": 1},
         "exit": {}, "sizing": {"method": "fixed", "contracts": 1}, "max_exposure_pct": 1.0}
    r.update(kw)
    return r


def expected_put(S, d, exp, iv=0.2, r=0.0):
    """Independent strike selection + price for a 0.25-delta short put (BSM, no skew)."""
    T = (exp - d).days / 365
    grid = strike_grid(S)
    dl = np.abs(bsm_greeks(S, grid, T, r, 0, iv, False)["delta"])
    ok = np.where((dl >= 0.2) & (dl <= 0.3))[0]
    k = float(grid[ok[np.argmin(np.abs(dl[ok] - 0.25))]])
    return k, float(bsm_price(S, k, T, r, 0, iv, False))


# ---------------------------------------------------------- calendar ----
def test_monthly_expirations_and_good_friday_shift():
    e = expirations_between(date(2025, 1, 1), date(2025, 12, 31), "monthly")
    assert date(2025, 4, 17) in e and date(2025, 4, 18) not in e      # 3rd Friday was Good Friday
    assert date(2025, 1, 17) in e and len(e) == 12
    w = expirations_between(date(2025, 1, 1), date(2025, 1, 31), "weekly")
    assert w == [date(2025, 1, 3), date(2025, 1, 10), date(2025, 1, 17), date(2025, 1, 24), date(2025, 1, 31)]


# ---------------------------------------------------- reference trades ---
def test_short_put_constant_price_expires_worthless_pnl_equals_premium():
    ds = tdays(START, date(2025, 6, 30))
    s = series_from([100.0] * len(ds), ds)
    res = run_backtest(s, put_rule(entry={"frequency": "daily", "max_open": 1}), ZERO, START, date(2025, 6, 30))
    assert res["trades"]
    total = 0.0
    for t in res["trades"]:
        if t["reason"] != "expiration":
            continue
        k, p = expected_put(100.0, date.fromisoformat(t["entry_date"]), date.fromisoformat(t["expiration"]))
        assert t["legs"][0]["strike"] == k
        assert t["pnl"] == pytest.approx(p * 100, abs=1e-6)
        total += t["pnl"]
    closed = [t for t in res["trades"] if t["reason"] == "expiration"]
    assert len(closed) >= 4
    # every trade is closed by the end date (end_of_period exit), so equity = capital + sum of trade P&L
    assert all(t["exit_date"] <= res["end"] for t in res["trades"])
    assert res["equity"][-1] == pytest.approx(100000 + sum(t["pnl"] for t in res["trades"]), abs=0.01)


def test_short_put_assigned_loss_equals_credit_minus_intrinsic():
    ds = tdays(START, date(2025, 3, 31))
    closes = np.linspace(100, 80, len(ds))
    s = series_from(closes, ds)
    res = run_backtest(s, put_rule(), ZERO, START, date(2025, 3, 31))
    t = res["trades"][0]
    assert t["reason"] == "expiration"
    k = t["legs"][0]["strike"]
    intrinsic = max(k - t["underlying_exit"], 0)
    assert intrinsic > 0
    assert t["pnl"] == pytest.approx((t["legs"][0]["entry_mid"] - intrinsic) * 100, abs=1e-6)


def test_spread_and_commission_costs():
    ds = tdays(START, date(2025, 3, 31))
    s = series_from([100.0] * len(ds), ds)
    cfg = {**ZERO, "spread_pct": 0.10, "commission_per_contract": 0.65, "fee_per_contract": 0.03}
    t = run_backtest(s, put_rule(), cfg, START, date(2025, 3, 31))["trades"][0]
    mid = t["legs"][0]["entry_mid"]
    assert t["legs"][0]["entry_fill"] == pytest.approx(mid * 0.95)               # sold at bid
    assert t["entry_cash"] == pytest.approx(-mid * 0.95 * 100 + 0.68)
    # expired worthless: no exit costs
    assert t["pnl"] == pytest.approx(mid * 0.95 * 100 - 0.68)


def test_profit_target_first_day_matches_independent_calculation():
    ds = tdays(START, date(2025, 4, 30))
    s = series_from([100.0] * len(ds), ds)
    res = run_backtest(s, put_rule(exit={"profit_target_pct": 0.5}), ZERO, START, date(2025, 4, 30))
    t = res["trades"][0]
    d0, exp = date.fromisoformat(t["entry_date"]), date.fromisoformat(t["expiration"])
    k = t["legs"][0]["strike"]
    p0 = float(bsm_price(100, k, (exp - d0).days / 365, 0, 0, 0.2, False))
    first = next(d for d in ds if d > d0 and float(bsm_price(100, k, (exp - d).days / 365, 0, 0, 0.2, False)) <= 0.5 * p0)
    assert t["reason"] == "profit_target" and t["exit_date"] == first.isoformat()
    assert t["pnl"] >= 0.5 * p0 * 100 - 1e-9


def test_covered_call_capped_payoff():
    ds = tdays(START, date(2025, 3, 31))
    closes = np.linspace(100, 125, len(ds))
    s = series_from(closes, ds)
    rule = template("covered_call", "XYZ")
    rule["entry"]["frequency"] = "monthly"
    t = run_backtest(s, rule, ZERO, START, date(2025, 3, 31))["trades"][0]
    k = t["legs"][0]["strike"]
    assert t["reason"] == "expiration" and t["underlying_exit"] > k
    assert t["pnl"] == pytest.approx((k - t["underlying_entry"] + t["legs"][0]["entry_mid"]) * 100, abs=1e-6)


# -------------------------------------------------- sizing & exposure ----
def test_risk_pct_sizing_bull_put_spread():
    ds = tdays(START, date(2025, 3, 31))
    s = series_from([100.0] * len(ds), ds)
    rule = template("bull_put_spread", "XYZ")
    rule["entry"]["frequency"] = "monthly"
    rule["sizing"] = {"method": "risk_pct", "pct": 0.02}
    t = run_backtest(s, rule, ZERO, START, date(2025, 3, 31))["trades"][0]
    width = t["legs"][0]["strike"] - t["legs"][1]["strike"]
    credit = t["legs"][0]["entry_fill"] - t["legs"][1]["entry_fill"]
    risk_pc = (width - credit) * 100
    assert t["contracts"] == math.floor(2000 / risk_pc)
    assert t["requirement"] == pytest.approx(width * 100 * t["contracts"])


def test_max_exposure_and_buying_power_skip():
    ds = tdays(START, date(2025, 3, 31))
    s = series_from([100.0] * len(ds), ds)
    small = {**ZERO, "capital": 10000}
    res = run_backtest(s, put_rule(max_exposure_pct=0.5), small, START, date(2025, 3, 31))
    assert not res["trades"] and res["skipped_entries"].get("max_exposure")
    res2 = run_backtest(s, put_rule(max_exposure_pct=1.0), {**ZERO, "capital": 5000}, START, date(2025, 3, 31))
    assert not res2["trades"] and res2["skipped_entries"].get("insufficient_buying_power")


def test_filters_and_cash_interest():
    ds = tdays(START, date(2025, 12, 31))
    s = series_from([100.0] * len(ds), ds, iv=0.2, r=0.05)
    rule = put_rule(entry={"frequency": "daily", "iv_min": 0.5})
    cfg = {**ZERO, "cash_interest": True}
    res = run_backtest(s, rule, cfg, START, date(2025, 12, 31))
    assert not res["trades"] and res["skipped_entries"]["iv_below_min"] > 200
    n = len(res["equity"]) - 1
    assert res["equity"][-1] == pytest.approx(100000 * (1 + 0.05 / 252) ** n, abs=0.01)
    trend = put_rule(entry={"frequency": "daily", "trend": "above_sma", "sma_days": 20})
    r2 = run_backtest(series_from(np.linspace(100, 90, len(ds)), ds), trend, ZERO, START, date(2025, 12, 31))
    assert r2["skipped_entries"].get("trend_filter", 0) > 100 and not r2["trades"]


def test_iv_proxies():
    rng = np.random.default_rng(3)
    c = 100 * np.exp(np.cumsum(0.01 * rng.standard_normal(300)))
    rv = realized_vol(c, 20)
    lr = np.diff(np.log(c))
    assert rv[100] == pytest.approx(lr[80:100].std(ddof=1) * math.sqrt(252))
    assert np.isnan(rv[19]) and np.isfinite(rv[20])
    ds = tdays(START, START + timedelta(days=500))[:300]
    bars = [{"date": d.isoformat(), "close": float(x)} for d, x in zip(ds, c)]
    vix = [{"date": d.isoformat(), "close": 20.0 + i % 5} for i, d in enumerate(ds[::2])]
    s = build_series(bars, {"method": "index", "index_symbol": "^VIX", "multiplier": 1.0}, {"method": "constant"}, vix)
    assert s.iv[1] == pytest.approx(0.20)  # forward-filled from day 0 (no future value used)
    assert s.iv[2] == pytest.approx(0.21)
    assert iv_rank(np.linspace(0.1, 0.3, 300), 299, 252) == pytest.approx(1.0)


# ------------------------------------------------------- look-ahead ------
def test_no_look_ahead():
    ds = tdays(date(2024, 1, 2), date(2025, 12, 31))
    rng = np.random.default_rng(5)
    a = 400 * np.exp(np.cumsum(0.011 * rng.standard_normal(len(ds))))
    cut = len(ds) // 2
    b = a.copy()
    b[cut:] = b[cut - 1] * np.exp(np.cumsum(0.03 * rng.standard_normal(len(ds) - cut)))  # different future
    cfgd = {"capital": 100000, "model": "bsm"}
    sa = build_series([{"date": d.isoformat(), "close": x} for d, x in zip(ds, a)], {"method": "realized"}, {"value": 0.04})
    sb = build_series([{"date": d.isoformat(), "close": x} for d, x in zip(ds, b)], {"method": "realized"}, {"value": 0.04})
    rule = template("iron_condor", "XYZ")
    ra = run_backtest(sa, rule, cfgd, date(2024, 3, 1), date(2025, 12, 31))
    rb = run_backtest(sb, rule, cfgd, date(2024, 3, 1), date(2025, 12, 31))
    cut_date = ds[cut]
    k = ra["dates"].index(cut_date.isoformat())
    assert ra["equity"][:k] == rb["equity"][:k]                 # identical until the data diverge
    ta = [t for t in ra["trades"] if date.fromisoformat(t["entry_date"]) < cut_date]
    tb = [t for t in rb["trades"] if date.fromisoformat(t["entry_date"]) < cut_date]
    assert len(ta) == len(tb) > 3
    for x, y in zip(ta, tb):
        assert x["entry_date"] == y["entry_date"] and x["legs"][0]["strike"] == y["legs"][0]["strike"]
        assert x["entry_cash"] == y["entry_cash"]
    assert ra["equity"][-1] != rb["equity"][-1]


# ---------------------------------------------------------- metrics ------
def test_metrics_hand_calculation():
    eq = np.array([100.0, 110.0, 99.0, 120.0])
    r = eq[1:] / eq[:-1] - 1
    assert sharpe(r, 0) == pytest.approx(r.mean() / r.std(ddof=1) * math.sqrt(252))
    dd = math.sqrt(np.mean(np.minimum(r, 0) ** 2))
    assert sortino(r, 0) == pytest.approx(r.mean() / dd * math.sqrt(252))
    assert drawdown_series(eq).min() == pytest.approx(99 / 110 - 1)
    ts = trade_stats([100, -50, 30], [10, 5, 20])
    assert ts["profit_factor"] == pytest.approx(2.6) and ts["win_rate"] == pytest.approx(2 / 3)
    assert ts["avg_loss"] == -50 and ts["avg_holding_days"] == pytest.approx(35 / 3)
    assert sharpe(np.full(50, 0.0001), 0.0) is None and sortino(np.full(50, 0.0001), 0.0) is None
    ds = [date(2025, 1, 2), date(2025, 1, 3), date(2025, 2, 3)]
    m = summarize(ds, np.array([101.0, 102.0, 105.0]), 100.0, 0.0, [], np.zeros(3), np.zeros(3, bool))
    assert m["total_return"] == pytest.approx(0.05) and m["max_drawdown"] == 0


# -------------------------------------------------------- optimiser ------
def _wf_series():
    ds = tdays(date(2021, 1, 4), date(2024, 12, 31))
    rng = np.random.default_rng(9)
    c = 300 * np.exp(np.cumsum(0.0004 + 0.011 * rng.standard_normal(len(ds))))
    return build_series([{"date": d.isoformat(), "close": x} for d, x in zip(ds, c)], {"method": "realized"},
                        {"value": 0.03})


def test_apply_params_and_grid_limits():
    r = apply_params(template("monthly_put_selling", "SPY"), {"dte_target": 45, "delta_target": 0.15,
                                                            "profit_target_pct": None})
    assert r["dte"] == {"target": 45, "min": 31, "max": 68}
    assert r["legs"][0]["select"]["target"] == 0.15 and r["exit"]["profit_target_pct"] is None
    assert len(combos({"dte_target": [30, 45], "delta_target": [0.2, 0.3], "stop_loss_pct": [1, 2, None]})) == 12
    with pytest.raises(ValueError):
        combos({"dte_target": list(range(1, 30)), "delta_target": [0.1 + i / 100 for i in range(20)]})


def test_optimize_in_and_out_of_sample():
    s = _wf_series()
    cfg = BTConfig(model="bsm")
    grid = {"delta_target": [0.15, 0.25, 0.35], "profit_target_pct": [0.5, None]}
    out = optimize(s, template("monthly_put_selling", "XYZ"), cfg, grid, date(2021, 3, 1), date(2024, 12, 31))
    assert out["n_combinations"] == 6
    scores = [r["is_score"] for r in out["results"]]
    assert scores == sorted(scores, reverse=True) and out["results"][0]["is_rank"] == 1
    assert date.fromisoformat(out["split_date"]) < date(2024, 12, 31)
    assert {r["oos_rank"] for r in out["results"]} == set(range(1, 7))


def test_walk_forward_folds_use_only_training_data():
    s = _wf_series()
    cfg = BTConfig(model="bsm")
    grid = {"delta_target": [0.15, 0.30]}
    rule = template("monthly_put_selling", "XYZ")
    wf = walk_forward(s, rule, cfg, grid, date(2021, 3, 1), date(2024, 12, 31), train_days=365, test_days=182)
    folds = wf["folds"]
    assert len(folds) >= 3
    for f, g in zip(folds, folds[1:]):
        assert f["test_end"] < g["test_start"] or f["test_end"] == g["test_start"] or \
            date.fromisoformat(g["test_start"]) > date.fromisoformat(f["test_start"])
        assert f["train_end"] < f["test_start"]
    # chosen parameters of fold 0 = best training score computed independently
    from app.backtest.engine import Backtester
    from app.backtest.optimize import score
    f0 = folds[0]
    a, b = date.fromisoformat(f0["train_start"]), date.fromisoformat(f0["train_end"])
    best = max(grid["delta_target"], key=lambda v: score(
        Backtester(s, apply_params(rule, {"delta_target": v}), cfg).run(a, b)["metrics"], "sharpe"))
    assert f0["chosen_params"]["delta_target"] == best
    assert len(wf["equity"]) == len(wf["dates"]) == len(wf["base_rule_equity"])


def test_rule_validation():
    with pytest.raises(ValueError):
        normalize_rule({"symbol": "SPY", "legs": []})
    with pytest.raises(ValueError):
        normalize_rule({"symbol": "SPY", "legs": [{"option_type": "put", "side": "sell",
                                                    "select": {"method": "offset", "from": 0, "width": 5}}]})
    with pytest.raises(ValueError):
        normalize_rule({"symbol": "SPY", "dte": {"target": 10, "min": 20, "max": 30},
                        "legs": [{"option_type": "put", "side": "sell", "select": {"method": "atm"}}]})
