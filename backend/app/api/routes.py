"""HTTP API."""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, select

from ..comparison.compare import compare
from ..db import (Account, JournalEntry, PositionLeg, SavedResult, SavedStrategy, SimulationSession, Strategy,
                  Trade)
from ..marketdata.base import ProviderError
from ..pricing import engine
from ..simulation import montecarlo
from ..simulation.calendar import last_trading_day_on_or_before
from ..simulation.regimes import list_presets, preset
from ..strategy import scenario as scen
from ..strategy.analytics import analyze
from ..strategy.legs import Leg, entry_cost, strategy_value
from ..strategy.margin import strategy_requirement
from ..strategy.templates import build, list_templates
from .schemas import (AccountIn, AccountPatch, BuildIn, CloseIn, CompareIn, JournalIn, MonteCarloIn, OrderIn,
                      RegimeIn, RollIn, ScenarioIn, SessionIn, StepIn, StrategyIn, StressIn, JumpIn)
from .limits import check_paths
from .state import AppState, clean

router = APIRouter(prefix="/api")


def get_state(request: Request) -> AppState:
    return request.app.state.app


def get_db(request: Request):
    db = request.app.state.app.Session()
    try:
        yield db
    finally:
        db.close()


def get_account(db, account_id: int) -> Account:
    a = db.get(Account, account_id)
    if not a:
        raise HTTPException(404, "account not found")
    return a


# ================================================================ market ==
@router.get("/market/search")
def search(q: str, st: AppState = Depends(get_state)):
    if not q.strip():
        return {"data": []}
    return clean(st.md.search(q))


@router.get("/market/quote/{symbol}")
def quote(symbol: str, st: AppState = Depends(get_state)):
    return clean(st.md.quote(symbol))


@router.get("/market/history/{symbol}")
def history(symbol: str, days: int = 365, st: AppState = Depends(get_state)):
    end = date.today()
    return clean(st.md.history(symbol, end - timedelta(days=days), end))


@router.get("/market/expirations/{symbol}")
def expirations(symbol: str, st: AppState = Depends(get_state)):
    env = st.md.expirations(symbol)
    today = date.today()
    env["data"] = [{"date": e, "dte": (date.fromisoformat(e) - today).days} for e in env["data"]]
    return clean(env)


@router.get("/market/chain/{symbol}")
def chain(symbol: str, expiration: str, st: AppState = Depends(get_state)):
    return clean(st.md.chain(symbol, expiration, st.model))


def atm_iv(st: AppState, symbol: str, min_dte: int = 20) -> tuple[float | None, str]:
    try:
        exps = st.md.expirations(symbol)["data"]
        if not exps:
            return None, "no expirations"
        today = date.today()
        pick = next((e for e in exps if (date.fromisoformat(e) - today).days >= min_dte), exps[-1])
        env = st.md.chain(symbol, pick, st.model)
        spot = env["underlying"]["price"]
        rows = [r for r in env["data"] if r.get("iv")]
        if not rows:
            return None, "no IV in chain"
        k = min({r["strike"] for r in rows}, key=lambda x: abs(x - spot))
        ivs = [r["iv"] for r in rows if r["strike"] == k]
        return float(sum(ivs) / len(ivs)), f"ATM IV {pick} K={k}"
    except ProviderError as e:
        return None, str(e)


@router.get("/market/atm_iv/{symbol}")
def atm_iv_ep(symbol: str, min_dte: int = 20, st: AppState = Depends(get_state)):
    v, src = atm_iv(st, symbol, min_dte)
    return {"symbol": symbol.upper(), "iv": v, "source": src}


@router.get("/market/dividends/{symbol}")
def dividends(symbol: str, st: AppState = Depends(get_state)):
    return clean(st.md.dividend_schedule(symbol))


@router.get("/market/providers")
def providers(st: AppState = Depends(get_state)):
    return clean(st.md.status())


# ============================================================== strategy ==
def price_legs(st: AppState, db, legs: list[Leg], account_id: int | None, basis: str):
    ctx = st.context_for(db, get_account(db, account_id)) if account_id else st.live_context()
    svc = st.account_service(db)
    sym = legs[0].symbol
    S, s_quality = ctx.spot(sym)
    q = ctx.dividend_yield(sym)
    quotes = []
    for l in legs:
        if l.kind == "stock":
            if basis != "given" or not l.entry_price:
                l.entry_price = S
            quotes.append({"bid": None, "ask": None, "mid": S, "iv": None, "quality": s_quality, "source": "spot"})
            continue
        px = ctx.option_quote(sym, l.option_type, l.strike, l.expiration, ref_iv=l.iv)
        if px.iv:
            l.iv = px.iv
        if px.multiplier:
            l.multiplier = px.multiplier
        if px.contract_symbol:
            l.contract_symbol = px.contract_symbol
        if basis == "natural":
            l.entry_price = svc.fill_price(l.side, px)[0]
        elif basis == "mid":
            l.entry_price = px.mid
        quotes.append({"bid": px.bid, "ask": px.ask, "mid": px.mid, "iv": px.iv, "quality": px.quality,
                       "source": px.source, "contract_symbol": px.contract_symbol})
    return legs, quotes, ctx, S, q, s_quality


def fees_for(st: AppState, legs: list[Leg]) -> float:
    e = st.settings["execution"]
    n = sum(l.quantity for l in legs if l.kind == "option")
    sh = sum(l.quantity for l in legs if l.kind == "stock")
    return n * (e["commission_per_contract"] + e["regulatory_fee_per_contract"]) + e["commission_per_order"] + \
        sh * e["commission_per_share"]


@router.get("/strategy/templates")
def templates():
    return list_templates()


@router.post("/strategy/build")
def build_strategy(body: BuildIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    sym = body.symbol.upper()
    ctx = st.context_for(db, get_account(db, body.account_id)) if body.account_id else st.live_context()
    S, _ = ctx.spot(sym)
    strikes_cache = {}

    def strikes_for(exp):
        if exp not in strikes_cache:
            try:
                rows = st.md.chain(sym, exp.isoformat(), st.model)["data"]
                strikes_cache[exp] = sorted({r["strike"] for r in rows})
            except Exception:
                strikes_cache[exp] = []
        return strikes_cache[exp] or None

    def sf(exp):
        v = strikes_for(exp)
        return v if v else None

    use_listed = body.account_id is None or get_account(db, body.account_id).kind != "simulation"
    legs = build(body.template_id, S, body.expirations, symbol=sym, width=body.width, distance=body.distance,
                 quantity=body.quantity, strikes_for=(lambda e: sf(e) or []) if use_listed and sf(body.expirations[0])
                 else None)
    legs, quotes, *_ = price_legs(st, db, legs, body.account_id, body.price_basis)
    return clean({"symbol": sym, "spot": S, "legs": [l.to_dict() for l in legs], "quotes": quotes})


def _legs_from(body) -> list[Leg]:
    if not body.legs:
        raise HTTPException(400, "no legs")
    return [l.to_leg(body.symbol) for l in body.legs]


@router.post("/strategy/analyze")
def analyze_strategy(body: StrategyIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    legs = _legs_from(body)
    legs, quotes, ctx, S, q, sq = price_legs(st, db, legs, body.account_id, body.price_basis)
    fees = fees_for(st, legs)
    acct = get_account(db, body.account_id) if body.account_id else None
    mode = (acct.settings.get("short_put_mode") if acct else st.settings["account_defaults"]["short_put_mode"])
    prices = [qq["mid"] for qq in quotes]
    req = strategy_requirement(legs, S, prices, mode)
    capital = max(req["requirement"] + entry_cost(legs) + fees, 0.0)
    a = analyze(legs, S, ctx.today, ctx.r, q, ctx.model, fees=fees, pop_sigma=body.pop_sigma, pop_mu=body.pop_mu,
                capital_required=capital)
    return clean({"symbol": body.symbol.upper(), "spot": S, "spot_quality": sq, "dividend_yield": q, "r": ctx.r,
                  "model": ctx.model, "valuation_date": ctx.today, "legs": [l.to_dict() for l in legs],
                  "quotes": quotes, "fees": fees, "margin": req, "analysis": a,
                  "price_basis": body.price_basis})


@router.post("/strategy/scenarios")
def scenarios(body: ScenarioIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    legs = _legs_from(body)
    legs, quotes, ctx, S, q, _ = price_legs(st, db, legs, body.account_id, body.price_basis)
    fees = fees_for(st, legs)
    req = strategy_requirement(legs, S, [qq["mid"] for qq in quotes],
                               st.settings["account_defaults"]["short_put_mode"])
    capital = max(req["requirement"] + entry_cost(legs) + fees, 0.0)
    grid = scen.scenario_grid(legs, S, ctx.today, ctx.r, q, ctx.model, body.moves, body.horizons, body.iv_shift,
                              capital, fees)
    combos = scen.vol_price_combos(legs, S, ctx.today, ctx.r, q, ctx.model, body.combo_horizon,
                                   [tuple(c) for c in body.combos] if body.combos else None, capital, fees)
    cv = scen.curves(legs, S, ctx.today, ctx.r, q, ctx.model, body.curve_dates, body.iv_shift, body.price_range,
                     fees=fees)
    expiry = analyze(legs, S, ctx.today, ctx.r, q, ctx.model, fees=fees, capital_required=capital,
                     curve_range=body.price_range)
    return clean({"spot": S, "valuation_date": ctx.today, "legs": [l.to_dict() for l in legs], "grid": grid,
                  "combos": combos, "curves": cv, "expiry": {k: expiry[k] for k in (
                      "curve", "breakevens", "max_profit", "max_loss", "unlimited_profit", "unlimited_loss",
                      "method", "evaluation_date")}, "capital": capital, "fees": fees,
                  "note": "Theoretical model values (risk-neutral pricing at the stated IV), not market quotes."})


@router.get("/strategies/saved")
def saved_list(db=Depends(get_db)):
    return [{"id": s.id, "name": s.name, "underlying": s.underlying, "template_id": s.template_id, "legs": s.legs,
             "notes": s.notes, "created_at": s.created_at.isoformat()} for s in
            db.scalars(select(SavedStrategy).order_by(SavedStrategy.id.desc()))]


@router.post("/strategies/saved")
def saved_create(body: dict, db=Depends(get_db)):
    s = SavedStrategy(name=body.get("name") or "Saved strategy", underlying=body["symbol"].upper(),
                      template_id=body.get("template_id"), legs=body["legs"], notes=body.get("notes", ""))
    db.add(s)
    db.commit()
    return {"id": s.id}


@router.delete("/strategies/saved/{sid}")
def saved_delete(sid: int, db=Depends(get_db)):
    db.execute(delete(SavedStrategy).where(SavedStrategy.id == sid))
    db.commit()
    return {"ok": True}


# ============================================================== accounts ==
def settle_paper_expirations(st: AppState, db, acct: Account) -> list[dict]:
    """Settle paper-account legs whose (effective) expiration is before today,
    using the historical close on the expiration day."""
    if acct.kind != "paper":
        return []
    svc = st.account_service(db)
    today = date.today()
    pending = [p for s in svc.open_strategies(acct) for p in s.legs
               if p.kind == "option" and p.status == "open" and last_trading_day_on_or_before(p.expiration) < today]
    if not pending:
        return []
    closes = {}
    for sym in {p.symbol for p in pending}:
        exps = [p.expiration for p in pending if p.symbol == sym]
        try:
            bars = st.md.history(sym, min(exps) - timedelta(days=7), max(exps) + timedelta(days=1))["data"]
            closes[sym] = {b["date"]: b["close"] for b in bars}
        except ProviderError:
            closes[sym] = {}
    missing = []

    def settle(sym, exp):
        d = last_trading_day_on_or_before(exp)
        for _ in range(5):
            v = closes.get(sym, {}).get(d.isoformat())
            if v:
                return v
            d -= timedelta(days=1)
        missing.append((sym, exp))
        raise LookupError
    events = []
    yesterday = today - timedelta(days=1)
    try:
        events = svc.process_expirations(acct, yesterday, settle)
    except LookupError:
        db.rollback()
        return [{"event": "settlement_price_missing", "detail": str(missing)}]
    return events


@router.get("/accounts")
def accounts(db=Depends(get_db)):
    rows = db.scalars(select(Account).where(Account.archived == False).order_by(Account.id))  # noqa: E712
    out = []
    for a in rows:
        sess = db.scalars(select(SimulationSession).where(SimulationSession.account_id == a.id)).first()
        out.append({"id": a.id, "name": a.name, "kind": a.kind, "starting_capital": a.starting_capital,
                    "cash": a.cash, "settings": a.settings, "clock_date": a.clock_date,
                    "session_id": sess.id if sess else None, "created_at": a.created_at.isoformat()})
    return clean(out)


@router.post("/accounts")
def create_account(body: AccountIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    a = st.account_service(db).create_account(body.name, body.starting_capital, acct_settings=body.settings)
    return {"id": a.id}


@router.patch("/accounts/{account_id}")
def patch_account(account_id: int, body: AccountPatch, db=Depends(get_db)):
    a = get_account(db, account_id)
    if body.name:
        a.name = body.name
    if body.settings:
        allowed = {"allow_naked_calls", "short_put_mode", "allow_constraint_override", "margin_mode", "risk_limits"}
        if body.settings.get("margin_mode") not in (None, "reg_t_strategy", "reg_t_pooled", "portfolio"):
            raise HTTPException(400, "margin_mode must be reg_t_strategy, reg_t_pooled or portfolio")
        a.settings = {**a.settings, **{k: v for k, v in body.settings.items() if k in allowed}}
    db.commit()
    return {"ok": True}


@router.post("/accounts/{account_id}/reset")
def reset_account(account_id: int, body: dict | None = None, db=Depends(get_db)):
    a = get_account(db, account_id)
    if a.kind != "paper":
        raise HTTPException(400, "simulation accounts are reset by starting a new session")
    sids = [s.id for s in db.scalars(select(Strategy).where(Strategy.account_id == a.id))]
    if sids:
        db.execute(delete(PositionLeg).where(PositionLeg.strategy_id.in_(sids)))
    db.execute(delete(Strategy).where(Strategy.account_id == a.id))
    db.execute(delete(Trade).where(Trade.account_id == a.id))
    db.execute(delete(JournalEntry).where(JournalEntry.account_id == a.id))
    if body and body.get("starting_capital"):
        a.starting_capital = float(body["starting_capital"])
    a.cash = a.starting_capital
    db.commit()
    return {"ok": True}


@router.delete("/accounts/{account_id}")
def archive_account(account_id: int, db=Depends(get_db)):
    a = get_account(db, account_id)
    a.archived = True
    sess = db.scalars(select(SimulationSession).where(SimulationSession.account_id == a.id)).first()
    if sess:
        sess.status = "archived"
    db.commit()
    return {"ok": True}


@router.get("/accounts/{account_id}/portfolio")
def portfolio(account_id: int, st: AppState = Depends(get_state), db=Depends(get_db)):
    a = get_account(db, account_id)
    events = settle_paper_expirations(st, db, a)
    pf = st.account_service(db).portfolio(a)
    pf["settlement_events"] = events
    return clean(pf)


@router.post("/accounts/{account_id}/orders/preview")
def order_preview(account_id: int, body: OrderIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    a = get_account(db, account_id)
    legs = [l.to_leg(body.symbol) for l in body.legs]
    return clean(st.account_service(db).preview_order(a, legs, body.acknowledge_unlimited, body.override,
                                                      body.strategy_id))


@router.post("/accounts/{account_id}/orders")
def order_submit(account_id: int, body: OrderIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    a = get_account(db, account_id)
    legs = [l.to_leg(body.symbol) for l in body.legs]
    res = st.account_service(db).submit_order(a, legs, body.name, body.template_id, body.journal,
                                              body.acknowledge_unlimited, body.override, body.strategy_id)
    return clean(res)


@router.post("/accounts/{account_id}/legs/{leg_id}/close")
def close_leg(account_id: int, leg_id: int, body: CloseIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    t = st.account_service(db).close_leg(get_account(db, account_id), leg_id, body.quantity)
    return {"trade_id": t.id, "price": t.price, "realized_pnl": t.realized_pnl}


@router.post("/accounts/{account_id}/strategies/{sid}/close")
def close_strategy(account_id: int, sid: int, st: AppState = Depends(get_state), db=Depends(get_db)):
    ts = st.account_service(db).close_strategy(get_account(db, account_id), sid)
    return {"trades": [{"id": t.id, "price": t.price, "realized_pnl": t.realized_pnl} for t in ts]}


@router.post("/accounts/{account_id}/legs/{leg_id}/roll")
def roll_leg(account_id: int, leg_id: int, body: RollIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    return clean(st.account_service(db).roll_leg(get_account(db, account_id), leg_id, body.expiration, body.strike,
                                                 body.quantity, body.acknowledge_unlimited))


@router.get("/accounts/{account_id}/trades")
def trades(account_id: int, db=Depends(get_db)):
    rows = db.scalars(select(Trade).where(Trade.account_id == account_id).order_by(Trade.id.desc()))
    strat_names = {s.id: s.name for s in db.scalars(select(Strategy).where(Strategy.account_id == account_id))}
    return clean([{c.name: getattr(t, c.name) for c in Trade.__table__.columns} | {
        "strategy_name": strat_names.get(t.strategy_id)} for t in rows])


@router.post("/accounts/{account_id}/stress")
def stress(account_id: int, body: StressIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    """Portfolio stress test: every underlying moves by the same %, IV shifts additively."""
    a = get_account(db, account_id)
    svc = st.account_service(db)
    ctx = st.context_for(db, a)
    pf = svc.portfolio(a, ctx)
    moves = body.moves or [-0.30, -0.20, -0.10, -0.05, 0.0, 0.05, 0.10, 0.20, 0.30]
    ivs = body.iv_shifts or [-0.10, 0.0, 0.10, 0.20]
    d = ctx.today + timedelta(days=body.days_forward)
    rows = []
    for dv in ivs:
        cells = []
        for m in moves:
            total = 0.0
            for s in pf["strategies"]:
                S = s["underlying_price"]
                if S is None:
                    continue
                q = ctx.dividend_yield(s["underlying"])
                legs = []
                for l in s["legs"]:
                    legs.append(Leg(kind=l["kind"], option_type=l["option_type"], side=l["side"],
                                    quantity=l["quantity"], strike=l["strike"],
                                    expiration=l["expiration"], entry_price=l["mark"], iv=l["iv"] or l["entry_iv"],
                                    multiplier=l["multiplier"], symbol=s["underlying"]))
                total += float(strategy_value(legs, [S * (1 + m)], d, ctx.r, q, ctx.model, dv)[0]) - entry_cost(legs)
            cells.append({"move": m, "pnl": total, "pct_equity": total / pf["account"]["equity"]
                          if pf["account"]["equity"] else None})
        rows.append({"iv_shift": dv, "cells": cells})
    return clean({"moves": moves, "iv_shifts": ivs, "date": d, "rows": rows, "equity": pf["account"]["equity"]})


def _history_pairs(st: AppState, symbol: str, start: date, end: date):
    try:
        bars = st.md.history(symbol, start, end)["data"]
        return [(date.fromisoformat(b["date"]), float(b["close"])) for b in bars if b.get("close")]
    except Exception:
        return []


@router.get("/accounts/{account_id}/risk")
def account_risk(account_id: int, benchmark: str = "SPY", lookback: int = 252, horizon: int = 1, n: int = 10000,
                 vol_index: str = "^VIX", st: AppState = Depends(get_state), db=Depends(get_db)):
    """Portfolio risk: betas/correlations, beta-weighted delta, correlated stress, historical scenarios, VaR/ES."""
    check_paths(n, "VaR simulation paths")
    from ..portfolio import risk as rk
    a = get_account(db, account_id)
    svc = st.account_service(db)
    ctx = st.context_for(db, a)
    pf = svc.portfolio(a, ctx)
    groups = {}
    for s_ in pf["strategies"]:
        if s_["underlying_price"] is None:
            continue
        sym = s_["underlying"]
        g = groups.setdefault(sym, {"S": s_["underlying_price"], "q": ctx.dividend_yield(sym), "legs": []})
        for l in s_["legs"]:
            g["legs"].append(Leg(kind=l["kind"], option_type=l["option_type"], side=l["side"], quantity=l["quantity"],
                                 strike=l["strike"], expiration=l["expiration"], entry_price=l["mark"],
                                 iv=l["iv"] or l["entry_iv"], multiplier=l["multiplier"], symbol=sym))
    if not groups:
        return clean({"empty": True, "message": "No open positions."})
    warnings = []
    end = ctx.today
    start = end - timedelta(days=int(lookback * 1.6) + 10)
    bench = benchmark.upper()
    closes = {sym: _history_pairs(st, sym, start, end) for sym in groups}
    bench_hist = closes.get(bench) or _history_pairs(st, bench, start, end)
    if bench_hist:
        closes[bench] = bench_hist
    else:
        warnings.append(f"No history for benchmark {bench}; betas set to 1.0.")
    stats = rk.return_stats(closes, bench if bench_hist else None, lookback)
    betas = {sym: stats["beta"].get(sym, 1.0) for sym in groups}
    for sym in groups:
        if sym not in stats["vol"]:
            warnings.append(f"No usable history for {sym}; its volatility defaults to its implied vol.")
    vols = {sym: stats["vol"].get(sym) or (np.mean([l.iv for l in g["legs"] if l.iv]) if any(l.iv for l in g["legs"]) else 0.25)
            for sym, g in groups.items()}
    syms_all = list(groups)
    if len(stats["symbols"]) and all(sym in stats["symbols"] for sym in syms_all):
        idx = [stats["symbols"].index(sym) for sym in syms_all]
        corr = np.array(stats["corr"])[np.ix_(idx, idx)]
    else:
        corr = np.eye(len(syms_all))
        if len(syms_all) > 1:
            warnings.append("Correlations unavailable for some underlyings; assumed uncorrelated.")
    delta_by = {sym: sum(st_l["greeks"]["delta"] for s_ in pf["strategies"] if s_["underlying"] == sym
                         for st_l in s_["legs"]) for sym in groups}
    bench_px = bench_hist[-1][1] if bench_hist else None
    bw = rk.beta_weighted_delta(delta_by, {k: g["S"] for k, g in groups.items()}, betas, bench_px)
    moves = [-0.20, -0.10, -0.05, -0.02, 0.0, 0.02, 0.05, 0.10, 0.20]
    stress = rk.correlated_stress(groups, betas, ctx.today, ctx.r, ctx.model, moves, [-0.05, 0.0, 0.05, 0.10, 0.20])
    # historical scenarios
    hist_rows = []
    for sc in rk.HISTORICAL_SCENARIOS:
        s0, s1 = date.fromisoformat(sc["start"]), date.fromisoformat(sc["end"])
        rets, src = {}, {}
        bser = _history_pairs(st, bench, s0 - timedelta(days=10), s1)
        bret = None
        if bser:
            b0, b1 = rk._close_on_or_before(bser, s0), rk._close_on_or_before(bser, s1)
            bret = (b1 / b0 - 1) if b0 and b1 else None
        for sym in groups:
            ser = _history_pairs(st, sym, s0 - timedelta(days=10), s1)
            c0, c1 = (rk._close_on_or_before(ser, s0), rk._close_on_or_before(ser, s1)) if ser else (None, None)
            if c0 and c1 and ser[0][0] <= s0:
                rets[sym], src[sym] = c1 / c0 - 1, "actual"
            elif bret is not None:
                rets[sym], src[sym] = betas.get(sym, 1.0) * bret, "beta x benchmark"
        vser = _history_pairs(st, vol_index, s0 - timedelta(days=10), s1)
        v0, v1 = (rk._close_on_or_before(vser, s0), rk._close_on_or_before(vser, s1)) if vser else (None, None)
        iv_rel = (v1 / v0 - 1) if v0 and v1 else 0.0
        tot, by = rk.historical_scenario_pnl(groups, ctx.today, ctx.r, ctx.model, rets, iv_rel)
        hist_rows.append({**sc, "pnl": tot if rets else None, "by_symbol": by, "returns": rets, "return_source": src,
                          "iv_relative_change": iv_rel if (v0 and v1) else None,
                          "note": None if rets else "no data for this window"})
    var = {h: rk.var_es(groups, vols, corr, syms_all, ctx.today, ctx.r, ctx.model, h, min(max(n, 1000), 50000))
           for h in sorted({1, horizon, 10})}
    return clean({"benchmark": bench, "benchmark_price": bench_px, "stats": stats, "betas": betas, "vols": vols,
                  "beta_weighted": bw, "delta_by_symbol": delta_by, "stress": {"moves": moves, "rows": stress},
                  "historical": hist_rows, "var": var, "equity": pf["account"]["equity"], "warnings": warnings,
                  "notes": ["Stress and scenario values are instantaneous theoretical revaluations from current marks.",
                            "VaR: correlated lognormal moves with historical vols/correlations, zero drift, IV held "
                            "constant, full repricing at the horizon date; delta-normal shown for comparison.",
                            "Historical scenarios apply each underlying's actual return over the window (or beta x "
                            "benchmark if missing) and the relative change of " + vol_index + " to every IV."]})


@router.get("/accounts/{account_id}/journal")
def journal_list(account_id: int, db=Depends(get_db)):
    names = {s.id: s.name for s in db.scalars(select(Strategy).where(Strategy.account_id == account_id))}
    rows = db.scalars(select(JournalEntry).where(JournalEntry.account_id == account_id).order_by(JournalEntry.id.desc()))
    return clean([{c.name: getattr(j, c.name) for c in JournalEntry.__table__.columns} |
                  {"strategy_name": names.get(j.strategy_id)} for j in rows])


@router.post("/accounts/{account_id}/journal")
def journal_create(account_id: int, body: JournalIn, db=Depends(get_db)):
    j = JournalEntry(account_id=account_id, **body.model_dump())
    db.add(j)
    db.commit()
    return {"id": j.id}


@router.put("/journal/{jid}")
def journal_update(jid: int, body: JournalIn, db=Depends(get_db)):
    from ..db import _utcnow
    j = db.get(JournalEntry, jid)
    if not j:
        raise HTTPException(404, "not found")
    for k, v in body.model_dump().items():
        setattr(j, k, v)
    j.updated_at = _utcnow()
    db.commit()
    return {"ok": True}


# ============================================================ simulation ==
@router.get("/sim/regimes")
def regimes():
    return list_presets()


def historical_correlation(st: AppState, assets: list[dict], lookback: int = 252):
    """Correlation matrix of daily log returns over the last `lookback` days (identity where unavailable)."""
    from ..portfolio.risk import return_stats
    syms = [a["symbol"] for a in assets]
    end = date.today()
    closes = {s_: _history_pairs(st, s_, end - timedelta(days=int(lookback * 1.6) + 10), end) for s_ in syms}
    stt = return_stats(closes, None, lookback)
    if all(s_ in stt["symbols"] for s_ in syms) and len(syms) > 1:
        idx = [stt["symbols"].index(s_) for s_ in syms]
        return np.array(stt["corr"])[np.ix_(idx, idx)].tolist(), "historical"
    return (np.eye(len(syms)).tolist() if len(syms) > 1 else 0.0), "unavailable (uncorrelated assumed)"


def regime_config(r: RegimeIn) -> dict:
    p = preset(r.preset)
    model = p.get("model") if (r.model == "gbm" and p.get("model")) else r.model
    return {"segments": r.segments or p["segments"], "shocks": r.shocks if r.shocks is not None else p["shocks"],
            "iv_dynamics": {**p["iv_dynamics"], **(r.iv_dynamics or {})}, "model": model,
            "heston": r.heston or {}, "markov": r.markov or p.get("markov"), "correlation": r.correlation,
            "regime_id": r.preset}


def asset_defaults(st: AppState, db, symbols: list[str], ctx, overrides: dict | None = None,
                   horizon_days: int | None = None, discrete_dividends: bool = True) -> list[dict]:
    out = []
    overrides = overrides or {}
    for s in symbols:
        s = s.upper()
        o = overrides.get(s, {})
        spot = o.get("spot")
        if spot is None:
            spot = ctx.spot(s)[0]
        iv0 = o.get("iv0")
        src = "user"
        if iv0 is None:
            if getattr(ctx, "kind", "") == "simulation" and s in getattr(ctx, "state", {}):
                iv0 = ctx.state[s]["base_iv"] + ctx.state[s]["iv_shift"]
                src = "simulation state"
            else:
                iv0, src = atm_iv(st, s)
        if not iv0:
            iv0, src = 0.25, "default 25% (no IV available)"
        divs = []
        if discrete_dividends and horizon_days and getattr(ctx, "kind", "") != "simulation":
            sch = st.md.dividend_schedule(s)
            lim = ctx.today + timedelta(days=int(horizon_days))
            divs = [{"date": e["ex_date"], "amount": e["amount"]} for e in sch.get("projected", [])
                    if date.fromisoformat(e["ex_date"]) <= lim]
        out.append({"symbol": s, "spot": float(spot), "iv0": float(iv0), "base_vol": float(o.get("base_vol") or iv0),
                    "div": float(o["div"]) if o.get("div") is not None else ctx.dividend_yield(s),
                    "iv_source": src, "dividends": divs})
    return out


@router.post("/sim/defaults")
def sim_defaults(body: dict, st: AppState = Depends(get_state), db=Depends(get_db)):
    ctx = st.live_context()
    return clean(asset_defaults(st, db, body.get("symbols", []), ctx))


@router.post("/sim/montecarlo")
def run_mc(body: MonteCarloIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    check_paths(body.n_paths)
    if body.account_id and not body.legs:
        a = get_account(db, body.account_id)
        ctx = st.context_for(db, a)
        pf = st.account_service(db).portfolio(a, ctx)
        legs = []
        for s in pf["strategies"]:
            for l in s["legs"]:
                legs.append(Leg(kind=l["kind"], option_type=l["option_type"], side=l["side"], quantity=l["quantity"],
                                strike=l["strike"], expiration=l["expiration"], entry_price=l["mark"],
                                iv=l["iv"] or l["entry_iv"], multiplier=l["multiplier"], symbol=s["underlying"]))
        if not legs:
            raise HTTPException(400, "account has no open positions")
        capital = body.capital or pf["account"]["equity"]
        fees = 0.0
        basis = "current marks (P&L from now)"
    else:
        if not body.legs or not body.symbol:
            raise HTTPException(400, "provide symbol + legs, or account_id")
        legs = [l.to_leg(body.symbol) for l in body.legs]
        legs, _, ctx, *_ = price_legs(st, db, legs, body.account_id, body.price_basis)
        capital = body.capital or 100000.0
        fees = fees_for(st, legs)
        basis = f"entry at {body.price_basis} prices"
    symbols = sorted({l.symbol for l in legs})
    overrides = {a.symbol.upper(): a.model_dump() for a in (body.assets or [])}
    hz = ((body.horizon or max([l.expiration for l in legs if l.kind == "option"] or [ctx.today + timedelta(days=30)]))
          - ctx.today).days + 5
    assets = asset_defaults(st, db, symbols, ctx, overrides, hz, body.discrete_dividends)
    cfg = {"assets": assets, **regime_config(body.regime), "seed": body.seed, "iv_surface": body.iv_surface}
    if cfg["correlation"] == "historical":
        cfg["correlation"], cfg["correlation_source"] = historical_correlation(st, assets)
    res = montecarlo.run(legs, cfg, ctx.today, ctx.r, ctx.model, horizon=body.horizon, n_paths=body.n_paths,
                         capital=capital, valuation_points=body.valuation_points, fees=fees)
    res["config"] = clean(cfg)
    res["legs"] = [l.to_dict() for l in legs]
    res["basis"] = basis
    res["data_quality"] = "simulated"
    if body.save_as:
        sr = SavedResult(kind="montecarlo", name=body.save_as, config=clean(body.model_dump()),
                         result=clean({k: v for k, v in res.items() if k != "samples"}))
        db.add(sr)
        db.commit()
        res["saved_id"] = sr.id
    return clean(res)


def session_detail(st: AppState, db, sess: SimulationSession) -> dict:
    acct = db.get(Account, sess.account_id)
    pf = st.account_service(db).portfolio(acct)
    return clean({"id": sess.id, "name": sess.name, "account_id": sess.account_id,
                  "source_account_id": sess.source_account_id, "config": sess.config, "seed": sess.seed,
                  "path_index": sess.path_index, "day_index": sess.day_index, "path": sess.path,
                  "history": sess.history, "status": sess.status, "portfolio": pf,
                  "at_end": sess.day_index >= len(sess.path["dates"]) - 1,
                  "next_expiration_index": st.session_manager(db).next_expiration_index(sess)})


@router.post("/sim/sessions")
def create_session(body: SessionIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    src = get_account(db, body.source_account_id) if body.source_account_id else None
    ctx = st.context_for(db, src) if src else st.live_context()
    pf = st.account_service(db).portfolio(src, ctx) if src else None
    syms = {s.upper() for s in body.symbols}
    if pf:
        syms |= {s["underlying"] for s in pf["strategies"]}
    if not syms:
        raise HTTPException(400, "choose at least one symbol (or a source account with positions)")
    overrides = {a.symbol.upper(): a.model_dump() for a in (body.assets or [])}
    assets = asset_defaults(st, db, sorted(syms), ctx, overrides, int(body.days * 1.5) + 7, body.discrete_dividends)
    cfg = {"assets": assets, **regime_config(body.regime), "days": body.days, "rate": st.r,
           "pricing_model": st.model}
    if cfg["correlation"] == "historical":
        cfg["correlation"], cfg["correlation_source"] = historical_correlation(st, assets)
    start = ctx.today
    sess = st.session_manager(db).create(body.name, cfg, body.seed, body.path_index, start, src, pf,
                                         body.starting_capital)
    return session_detail(st, db, sess)


@router.get("/sim/sessions")
def list_sessions(db=Depends(get_db)):
    rows = db.scalars(select(SimulationSession).where(SimulationSession.status == "active")
                      .order_by(SimulationSession.id.desc()))
    return clean([{"id": s.id, "name": s.name, "account_id": s.account_id, "seed": s.seed, "path_index": s.path_index,
                   "day_index": s.day_index, "days": len(s.path["dates"]) - 1, "date": s.path["dates"][s.day_index],
                   "regime": s.config.get("regime_id"), "symbols": list(s.path["spot"].keys()),
                   "created_at": s.created_at.isoformat()} for s in rows])


def _session(db, sid) -> SimulationSession:
    s = db.get(SimulationSession, sid)
    if not s:
        raise HTTPException(404, "session not found")
    return s


@router.get("/sim/sessions/{sid}")
def get_session(sid: int, st: AppState = Depends(get_state), db=Depends(get_db)):
    return session_detail(st, db, _session(db, sid))


@router.post("/sim/sessions/{sid}/step")
def step_session(sid: int, body: StepIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    sess = _session(db, sid)
    res = st.session_manager(db).step(sess, body.n)
    return clean({**res, "detail": session_detail(st, db, sess)})


@router.post("/sim/sessions/{sid}/jump")
def jump_session(sid: int, body: JumpIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    sess = _session(db, sid)
    mgr = st.session_manager(db)
    last = len(sess.path["dates"]) - 1
    if body.target == "end":
        target = last
    elif body.target == "expiration":
        target = mgr.next_expiration_index(sess)
        if target is None:
            raise HTTPException(400, "no open option expirations ahead")
    else:
        if not body.date:
            raise HTTPException(400, "date required")
        dates = [date.fromisoformat(d) for d in sess.path["dates"]]
        target = max([i for i, d in enumerate(dates) if d <= body.date] or [0])
    n = max(target - sess.day_index, 0)
    res = mgr.step(sess, n) if n else {"steps": [], "events": [], "day_index": sess.day_index}
    return clean({**res, "detail": session_detail(st, db, sess)})


@router.post("/sim/sessions/{sid}/extend")
def extend_session(sid: int, body: dict, st: AppState = Depends(get_state), db=Depends(get_db)):
    sess = _session(db, sid)
    st.session_manager(db).extend(sess, int(body.get("days", 21)))
    return session_detail(st, db, sess)


@router.delete("/sim/sessions/{sid}")
def delete_session(sid: int, db=Depends(get_db)):
    sess = _session(db, sid)
    sess.status = "archived"
    a = db.get(Account, sess.account_id)
    if a:
        a.archived = True
    db.commit()
    return {"ok": True}


# ============================================================ comparison ==
@router.post("/compare")
def compare_ep(body: CompareIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    check_paths(body.n_paths)
    sym = body.symbol.upper()
    ctx = st.live_context()
    S, _ = ctx.spot(sym)
    q = ctx.dividend_yield(sym)
    cands = []
    for c in body.candidates:
        if c.legs:
            legs = [l.to_leg(sym) for l in c.legs]
            name = c.name or "Custom"
        else:
            strikes = {}

            def sf(exp, strikes=strikes):
                if exp not in strikes:
                    try:
                        strikes[exp] = sorted({r["strike"] for r in st.md.chain(sym, exp.isoformat(), st.model)["data"]})
                    except Exception:
                        strikes[exp] = []
                return strikes[exp]
            legs = build(c.template_id, S, body.expirations, symbol=sym, width=c.width, distance=c.distance,
                         quantity=c.quantity, strikes_for=sf if sf(body.expirations[0]) else None)
            from ..strategy.templates import TEMPLATES
            name = c.name or TEMPLATES[c.template_id]["name"]
        legs, *_ = price_legs(st, db, legs, None, body.price_basis)
        cands.append({"name": name, "legs": legs, "template_id": c.template_id})
    names = [c["name"] for c in cands]
    for i, c in enumerate(cands):
        if names.count(c["name"]) > 1:
            c["name"] = f"{c['name']} #{i + 1}"
    front = min(body.expirations)
    horizon_days = body.horizon_days or max((front - ctx.today).days, 1)
    vol = body.volatility
    if not vol:
        vol, _ = atm_iv(st, sym)
        vol = vol or 0.25
    T = horizon_days / 365.0
    iv0 = vol
    if body.regime:
        rc = regime_config(body.regime)
    else:
        mu = math.log(1 + body.move) / T + q
        rc = {"segments": [{"days": None, "mu": mu, "vol_mult": 1.0,
                            "iv_mult": max((iv0 + body.iv_change) / iv0, 0.05), "jump_intensity": 0.0,
                            "jump_mean": 0.0, "jump_std": 0.0, "mean_reversion": 0.0}],
              "shocks": [], "iv_dynamics": {"kappa": 4.0, "vol_of_vol": 0.0, "spot_vol_corr": -0.7,
                                            "jump_iv_beta": 1.0},
              "model": "gbm", "correlation": 0.0, "regime_id": "expectation"}
    cfg = {"assets": [{"symbol": sym, "spot": S, "iv0": iv0, "base_vol": vol, "div": q}], **rc, "seed": body.seed}
    expectation = {"move": body.move, "horizon": ctx.today + timedelta(days=horizon_days), "volatility": vol,
                   "iv_change": body.iv_change}
    res = compare(cands, S, ctx.today, ctx.r, q, expectation, cfg, ctx.model, body.n_paths, body.capital,
                  st.settings["account_defaults"]["short_put_mode"],
                  st.settings["execution"]["commission_per_contract"] +
                  st.settings["execution"]["regulatory_fee_per_contract"])
    res["config"] = clean(cfg)
    if body.save_as:
        sr = SavedResult(kind="comparison", name=body.save_as, config=clean(body.model_dump()), result=clean(res))
        db.add(sr)
        db.commit()
        res["saved_id"] = sr.id
    return clean(res)


@router.get("/results")
def results(kind: str | None = None, db=Depends(get_db)):
    q = select(SavedResult).order_by(SavedResult.id.desc())
    if kind:
        q = q.where(SavedResult.kind == kind)
    return [{"id": r.id, "kind": r.kind, "name": r.name, "created_at": r.created_at.isoformat()} for r in db.scalars(q)]


@router.get("/results/{rid}")
def result(rid: int, db=Depends(get_db)):
    r = db.get(SavedResult, rid)
    if not r:
        raise HTTPException(404, "not found")
    return {"id": r.id, "kind": r.kind, "name": r.name, "config": r.config, "result": r.result,
            "created_at": r.created_at.isoformat()}


@router.delete("/results/{rid}")
def result_delete(rid: int, db=Depends(get_db)):
    db.execute(delete(SavedResult).where(SavedResult.id == rid))
    db.commit()
    return {"ok": True}


# ============================================================== settings ==
@router.get("/settings")
def get_settings(st: AppState = Depends(get_state)):
    return clean({"settings": st.settings, "providers": st.md.status(), "key_storage": st.secrets.backend})


@router.put("/settings")
def put_settings(body: dict, st: AppState = Depends(get_state)):
    from .state import deep_merge
    new = deep_merge(st.settings, body)
    p = new["pricing"]
    if not (-0.05 <= float(p["risk_free_rate"]) <= 0.25):
        raise HTTPException(400, "risk-free rate must be between -5% and 25%")
    if p["model"] not in engine.MODELS:
        raise HTTPException(400, f"model must be one of {engine.MODELS}")
    for sym, inst in (new.get("synthetic_instruments") or {}).items():
        if float(inst.get("spot", 0)) <= 0 or not (0.01 <= float(inst.get("iv", 0)) <= 3):
            raise HTTPException(400, f"synthetic instrument {sym}: spot must be > 0 and IV between 1% and 300%")
    st.save_settings(new)
    st.cache.clear()
    return clean({"settings": st.settings})


@router.put("/settings/keys/{provider}")
def put_key(provider: str, body: dict, st: AppState = Depends(get_state)):
    if provider not in ("tradier", "massive", "alphavantage", "fmp"):
        raise HTTPException(400, "unknown provider")
    st.secrets.set(provider, (body.get("key") or "").strip() or None)
    st.md = st._build_md()
    st.cache.clear()
    return st.secrets.describe(provider)


@router.post("/settings/cache/clear")
def clear_cache(st: AppState = Depends(get_state)):
    st.cache.clear()
    return {"ok": True}
