"""End-to-end API tests against the offline SIMULATED provider (no network)."""
from conftest import fresh_db_url
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.state import AppState
from app.main import create_app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("lab")
    st = AppState(db_url=fresh_db_url(f"sqlite:///{d / 'db.sqlite'}"), cache_path=d / "cache.db",
                  secrets_path=d / "secrets.json", use_keyring=False)
    s = st.settings
    s["market_data"]["primary"] = "simulated"
    s["synthetic_instruments"]["QQQX"] = {"name": "Synthetic tech ETF", "spot": 500.0, "iv": 0.2, "skew": 0.1,
                                          "div_yield": 0.006}
    st.save_settings(s)
    return TestClient(create_app(st))


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def test_market_endpoints(client):
    res = ok(client.get("/api/market/search", params={"q": "qqqx"}))
    assert res["data"][0]["symbol"] == "QQQX" and res["quality"] == "simulated"
    q = ok(client.get("/api/market/quote/QQQX"))
    assert q["data"]["price"] == 500 and q["provider"] == "simulated"
    exps = ok(client.get("/api/market/expirations/QQQX"))["data"]
    assert len(exps) > 5
    ch = ok(client.get("/api/market/chain/QQQX", params={"expiration": exps[4]["date"]}))
    assert ch["underlying"]["dividend_yield"] == 0.006
    atm = [r for r in ch["data"] if r["moneyness"] == "ATM"]
    assert atm and atm[0]["iv_source"] == "model_from_mid" and atm[0]["greeks"]["delta"] is not None
    assert ok(client.get("/api/market/history/QQQX", params={"days": 30}))["quality"] == "simulated"
    assert ok(client.get("/api/market/providers"))["primary"] == "simulated"
    r = client.get("/api/market/quote/AAPL")
    assert r.status_code in (404, 502)  # simulated provider never fabricates a real symbol


def test_builder_analyze_scenarios_and_trade_flow(client):
    exps = [e["date"] for e in ok(client.get("/api/market/expirations/QQQX"))["data"]]
    front = next(e for e in exps if 25 <= (date.fromisoformat(e) - date.today()).days <= 70)
    b = ok(client.post("/api/strategy/build", json={"template_id": "iron_condor", "symbol": "QQQX",
                                                     "expirations": [front]}))
    ks = [l["strike"] for l in b["legs"]]
    assert ks == sorted(ks) and len(set(ks)) == 4
    a = ok(client.post("/api/strategy/analyze", json={"symbol": "QQQX", "legs": b["legs"]}))
    an = a["analysis"]
    assert an["net_premium_type"] == "credit" and an["max_loss"] < 0 < an["max_profit"]
    assert len(an["breakevens"]) == 2 and 0 < an["probability_of_profit"] < 1
    assert a["margin"]["method"] == "expiration_worst_case"
    sc = ok(client.post("/api/strategy/scenarios", json={"symbol": "QQQX", "legs": b["legs"]}))
    assert len(sc["grid"]["horizons"][0]["cells"]) == 9 and len(sc["combos"]["rows"]) == 8
    assert sc["curves"]["series"][-1]["date"] == front
    # submit to paper account (id 1)
    pv = ok(client.post("/api/accounts/1/orders/preview", json={"symbol": "QQQX", "legs": b["legs"]}))
    assert pv["accepted"]
    res = ok(client.post("/api/accounts/1/orders", json={"symbol": "QQQX", "legs": b["legs"], "name": "IC test",
                                                          "template_id": "iron_condor",
                                                          "journal": {"reason": "range view"}}))
    pf = ok(client.get("/api/accounts/1/portfolio"))
    assert pf["account"]["identity_check"] < 1e-6 and len(pf["strategies"]) == 1
    assert pf["strategies"][0]["legs"][0]["mark_quality"] == "simulated"
    assert ok(client.get("/api/accounts/1/journal"))[0]["reason"] == "range view"
    assert len(ok(client.get("/api/accounts/1/trades"))) == 4
    stress = ok(client.post("/api/accounts/1/stress", json={}))
    assert len(stress["rows"]) == 4
    # naked call rejected with a clear violation
    r = client.post("/api/accounts/1/orders", json={"symbol": "QQQX", "legs": [
        {"option_type": "call", "side": "sell", "strike": 520, "expiration": front}]})
    assert r.status_code == 422 and "naked" in r.json()["error"].lower()
    return res["strategy_id"]


def test_monte_carlo_endpoints(client):
    exps = [e["date"] for e in ok(client.get("/api/market/expirations/QQQX"))["data"]]
    front = exps[3]
    mc = ok(client.post("/api/sim/montecarlo", json={
        "symbol": "QQQX", "legs": [{"option_type": "call", "side": "buy", "strike": 500, "expiration": front}],
        "n_paths": 500, "seed": 3, "regime": {"preset": "high_volatility"}, "save_as": "mc test"}))
    assert mc["n_paths"] == 500 and mc["stats"]["worst"] < 0 and mc["saved_id"]
    mc2 = ok(client.post("/api/sim/montecarlo", json={"account_id": 1, "n_paths": 200, "seed": 3}))
    assert mc2["basis"].startswith("current marks")
    assert ok(client.get("/api/results", params={"kind": "montecarlo"}))[0]["name"] == "mc test"


def test_session_fast_forward(client):
    sess = ok(client.post("/api/sim/sessions", json={"name": "ff", "source_account_id": 1, "days": 80,
                                                       "seed": 9, "path_index": 2,
                                                       "regime": {"preset": "sideways"}}))
    sid, acct = sess["id"], sess["account_id"]
    assert sess["portfolio"]["account"]["kind"] == "simulation"
    assert abs(sess["portfolio"]["account"]["unrealized_pnl"]) < 1e-6  # re-based at marks
    st1 = ok(client.post(f"/api/sim/sessions/{sid}/step", json={"n": 5}))
    assert st1["day_index"] == 5 and len(st1["steps"]) == 5
    j = ok(client.post(f"/api/sim/sessions/{sid}/jump", json={"target": "expiration"}))
    d = j["detail"]
    opts = [l for s in d["portfolio"]["strategies"] for l in s["legs"] if l["kind"] == "option"]
    assert not opts and d["portfolio"]["account"]["identity_check"] < 1e-6
    assert j["events"]
    # trade inside the session using the sim account
    exps = [e["date"] for e in ok(client.get("/api/market/expirations/QQQX"))["data"]]
    later = [e for e in exps if date.fromisoformat(e) > date.fromisoformat(d["path"]["dates"][d["day_index"]])][2]
    o = ok(client.post(f"/api/accounts/{acct}/orders", json={"symbol": "QQQX", "legs": [
        {"option_type": "put", "side": "buy", "strike": 480, "expiration": later, "iv": 0.22}]}))
    t = ok(client.get(f"/api/accounts/{acct}/trades"))
    assert t[0]["data_quality"] == "simulated"
    # paper account untouched by the simulation
    assert len(ok(client.get("/api/accounts/1/portfolio"))["strategies"]) == 1
    assert ok(client.get("/api/sim/sessions"))[0]["id"] == sid


def test_comparison(client):
    exps = [e["date"] for e in ok(client.get("/api/market/expirations/QQQX"))["data"]]
    front = next(e for e in exps if 25 <= (date.fromisoformat(e) - date.today()).days <= 70)
    res = ok(client.post("/api/compare", json={
        "symbol": "QQQX", "expirations": [front], "move": 0.10, "n_paths": 400, "seed": 1,
        "candidates": [{"template_id": "long_call"}, {"template_id": "bull_call_spread"},
                       {"template_id": "short_put"}, {"template_id": "bull_put_spread"},
                       {"template_id": "synthetic_long"}]}))
    names = [r["name"] for r in res["results"]]
    assert len(names) == 5 and set(res["rankings"]["lowest_capital"]) == set(names)
    lc = next(r for r in res["results"] if r["name"] == "Long Call")
    assert lc["unlimited_profit"] and lc["expected_pnl"] > 0
    assert res["rankings"]["lowest_max_loss"][-1] == "Synthetic Long Stock"


def test_settings_and_keys(client):
    s = ok(client.get("/api/settings"))
    assert s["key_storage"] == "file"
    r = ok(client.put("/api/settings/keys/tradier", json={"key": "abcd1234"}))
    assert r["configured"] and r["last4"] == "1234"
    full = ok(client.get("/api/settings"))
    assert "abcd1234" not in str(full)                  # key never returned
    ok(client.put("/api/settings", json={"pricing": {"risk_free_rate": 0.045}}))
    assert ok(client.get("/api/settings"))["settings"]["pricing"]["risk_free_rate"] == 0.045
    assert client.put("/api/settings", json={"pricing": {"model": "magic"}}).status_code == 400


def test_backtest_endpoints(client):
    tpls = ok(client.get("/api/backtest/templates"))
    assert {t["id"] for t in tpls} >= {"monthly_put_selling", "long_call", "covered_call"}
    assert len(ok(client.get("/api/backtest/periods"))) >= 4
    rule = next(t for t in tpls if t["id"] == "monthly_put_selling")
    rule = {k: v for k, v in rule.items() if k != "id"} | {"symbol": "QQQX"}
    rid = ok(client.post("/api/backtest/rules", json={"name": "PS test", "rule": rule}))["id"]
    assert ok(client.get("/api/backtest/rules"))[0]["id"] == rid
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=500)
    data = {"start": start.isoformat(), "end": end.isoformat(), "capital": 100000, "model": "bsm",
            "rate": {"method": "constant", "value": 0.04}}
    res = ok(client.post("/api/backtest/run", json={**data, "rule_id": rid}))
    assert res["price_quality"] == "reconstructed" and res["saved_id"]
    assert res["sources"]["underlying_quality"] == "simulated" and any("SIMULATED" in w for w in res["warnings"])
    assert abs(res["identity_check"]) < 0.05 and res["metrics"]["trades"] > 0
    assert len(res["dates"]) == len(res["equity"]) == len(res["benchmark_equity"])
    cc = next(t for t in tpls if t["id"] == "covered_call")
    cmp = ok(client.post("/api/backtest/compare", json={**data, "rule_ids": [rid],
                                                         "rules": [{k: v for k, v in cc.items() if k != "id"} | {"symbol": "QQQX"}]}))
    assert len(cmp["results"]) == 2
    opt = ok(client.post("/api/backtest/optimize", json={**data, "rule": rule, "grid": {"delta_target": [0.2, 0.3]},
                                                          "objective": "sharpe", "save_as": "opt"}))
    assert opt["n_combinations"] == 2 and opt["saved_id"]
    wf = ok(client.post("/api/backtest/optimize", json={**data, "rule": rule, "grid": {"delta_target": [0.2, 0.3]},
                                                         "mode": "walk_forward", "train_days": 180, "test_days": 90}))
    assert len(wf["folds"]) >= 2
    assert ok(client.get("/api/results", params={"kind": "backtest"}))
    assert client.post("/api/backtest/run", json={**data, "rule": {"symbol": "QQQX", "legs": []}}).status_code == 400


def test_phase5_endpoints(client):
    dv = ok(client.get("/api/market/dividends/QQQX"))
    assert dv["frequency"] == "quarterly" and dv["projected"]
    ok(client.patch("/api/accounts/1", json={"settings": {"margin_mode": "portfolio"}}))
    pf = ok(client.get("/api/accounts/1/portfolio"))
    assert pf["margin"]["mode"] == "portfolio" and "risk_limits" in pf
    assert client.patch("/api/accounts/1", json={"settings": {"margin_mode": "magic"}}).status_code == 400
    ok(client.patch("/api/accounts/1", json={"settings": {"margin_mode": "reg_t_strategy"}}))
    risk = ok(client.get("/api/accounts/1/risk", params={"benchmark": "QQQX", "n": 2000}))
    assert risk["betas"]["QQQX"] == pytest.approx(1.0)
    assert set(risk["var"]) >= {"1", "10"} and risk["stress"]["rows"]
    assert len(risk["historical"]) >= 5
    mc = ok(client.post("/api/sim/montecarlo", json={"account_id": 1, "n_paths": 200, "seed": 2,
                                                      "regime": {"preset": "markov_switching"},
                                                      "iv_surface": {"mode": "sticky_moneyness", "skew": 0.1, "term_beta": 0.3}}))
    assert mc["config"]["model"] == "regime_switching"
