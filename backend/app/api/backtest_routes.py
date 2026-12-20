"""Backtesting API (Phase 4)."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from ..backtest.data import build_series
from ..backtest.engine import BTConfig, run_backtest
from ..backtest.optimize import OBJECTIVES, optimize, walk_forward
from ..backtest.rules import PERIODS, list_templates, normalize_rule
from ..db import BacktestRule, SavedResult, _utcnow
from .routes import get_db, get_state
from .limits import check_combos, check_period
from .state import AppState, clean

router = APIRouter(prefix="/api/backtest")

WARMUP_DAYS = 450  # history fetched before the start date for indicators (vol, SMA, IV rank)


class DataIn(BaseModel):
    start: date
    end: date
    capital: float = Field(100000, gt=0)
    iv: dict = {"method": "realized", "window": 20, "multiplier": 1.1}
    rate: dict | None = None          # {"method":"constant","value":0.04} | {"method":"series","symbol":"^IRX"}
    model: Literal["bsm", "baw"] = "baw"
    skew: float = 0.10
    spread_pct: float = 0.04
    min_spread: float = 0.05
    div_yield: float | None = None    # None = provider's current trailing yield (approximation)
    cash_interest: bool = True


class RunIn(DataIn):
    rule: dict | None = None
    rule_id: int | None = None
    name: str | None = None
    save: bool = True


class CompareIn(DataIn):
    rules: list[dict] = []
    rule_ids: list[int] = []
    save_as: str | None = None


class OptimizeIn(DataIn):
    rule: dict
    grid: dict
    objective: str = "sharpe"
    mode: Literal["split", "walk_forward"] = "split"
    is_fraction: float = 0.7
    train_days: int = 730
    test_days: int = 182
    save_as: str | None = None


def _rule(db, body) -> dict:
    if getattr(body, "rule", None):
        return normalize_rule(body.rule)
    if getattr(body, "rule_id", None):
        r = db.get(BacktestRule, body.rule_id)
        if not r:
            raise HTTPException(404, "rule not found")
        return normalize_rule(r.rule)
    raise HTTPException(400, "provide a rule or rule_id")


def _prepare(st: AppState, symbol: str, body: DataIn):
    check_period(body.start, body.end)
    if body.end <= body.start:
        raise HTTPException(400, "end must be after start")
    if body.end > date.today():
        body.end = date.today()
    warm = body.start - timedelta(days=WARMUP_DAYS)
    env = st.md.history(symbol, warm, body.end)
    bars = env["data"]
    if not bars:
        raise HTTPException(404, f"no price history for {symbol}")
    iv_bars = rate_bars = None
    if body.iv.get("method") == "index":
        if not body.iv.get("index_symbol"):
            raise HTTPException(400, "volatility index symbol required (e.g. ^VIX)")
        iv_bars = st.md.history(body.iv["index_symbol"], warm, body.end)["data"]
    rate = body.rate or {"method": "constant", "value": st.r}
    if rate.get("method") == "series":
        rate_bars = st.md.history(rate.get("symbol", "^IRX"), warm, body.end)["data"]
    series = build_series(bars, body.iv, rate, iv_bars, rate_bars)
    first = series.dates[0]
    q, qsrc = (body.div_yield, "user") if body.div_yield is not None else st.md.dividend_yield(symbol)
    if body.div_yield is None:
        qsrc = f"{qsrc} (current trailing yield applied to the whole period - approximation)"
    e = st.settings["execution"]
    cfg = BTConfig(capital=body.capital, model=body.model, div_yield=float(q), skew=body.skew,
                   commission_per_contract=e["commission_per_contract"], fee_per_contract=e["regulatory_fee_per_contract"],
                   commission_per_order=e["commission_per_order"], spread_pct=body.spread_pct, min_spread=body.min_spread,
                   short_put_mode=st.settings["account_defaults"]["short_put_mode"], cash_interest=body.cash_interest)
    quality = "simulated" if env["quality"] == "simulated" else "historical"
    series.sources.update({
        "underlying": f"{env['provider_name']} daily closes ({quality})", "underlying_quality": quality,
        "dividend_yield": f"{float(q):.2%} - {qsrc}",
        "first_available": first.isoformat(),
        "survivorship": "Only symbols your provider still lists can be tested; delisted symbols are unavailable.",
    })
    warnings = []
    if first > body.start - timedelta(days=30):
        warnings.append(f"History starts {first}; indicators need warm-up, early entries may be skipped.")
    if quality == "simulated":
        warnings.append("Underlying history is SIMULATED (synthetic instrument), not market data.")
    return series, cfg, warnings


@router.get("/templates")
def templates():
    return clean(list_templates())


@router.get("/periods")
def periods():
    return PERIODS


@router.get("/rules")
def rules(db=Depends(get_db)):
    return clean([{"id": r.id, "name": r.name, "rule": r.rule, "updated_at": r.updated_at.isoformat()}
                  for r in db.scalars(select(BacktestRule).order_by(BacktestRule.id.desc()))])


@router.post("/rules")
def save_rule(body: dict, db=Depends(get_db)):
    rule = normalize_rule(body.get("rule") or {})
    name = body.get("name") or rule["name"]
    rule["name"] = name
    if body.get("id"):
        r = db.get(BacktestRule, int(body["id"]))
        if not r:
            raise HTTPException(404, "rule not found")
        r.name, r.rule, r.updated_at = name, rule, _utcnow()
    else:
        r = BacktestRule(name=name, rule=rule)
        db.add(r)
    db.commit()
    return {"id": r.id}


@router.delete("/rules/{rid}")
def delete_rule(rid: int, db=Depends(get_db)):
    db.execute(delete(BacktestRule).where(BacktestRule.id == rid))
    db.commit()
    return {"ok": True}


@router.post("/run")
def run(body: RunIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    check_period(body.start, body.end)
    rule = _rule(db, body)
    series, cfg, warnings = _prepare(st, rule["symbol"], body)
    res = run_backtest(series, rule, cfg, body.start, body.end)
    res["warnings"] = warnings
    if body.save:
        name = body.name or f"{rule['name']} | {rule['symbol']} {res['start']}..{res['end']}"
        sr = SavedResult(kind="backtest", name=name, config=clean(body.model_dump()), result=clean(res))
        db.add(sr)
        db.commit()
        res["saved_id"] = sr.id
    return clean(res)


@router.post("/compare")
def compare_rules(body: CompareIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    check_period(body.start, body.end)
    rules_ = [normalize_rule(r) for r in body.rules]
    for rid in body.rule_ids:
        r = db.get(BacktestRule, rid)
        if r:
            rules_.append(normalize_rule(r.rule))
    if len(rules_) < 2:
        raise HTTPException(400, "select at least two rules")
    cache, out, warnings = {}, [], []
    for r in rules_:
        if r["symbol"] not in cache:
            cache[r["symbol"]] = _prepare(st, r["symbol"], body)
        series, cfg, w = cache[r["symbol"]]
        warnings += w
        res = run_backtest(series, r, cfg, body.start, body.end)
        out.append({"name": r["name"], "symbol": r["symbol"], "metrics": res["metrics"], "dates": res["dates"],
                    "equity": res["equity"], "drawdown": res["drawdown"], "benchmark": res["benchmark"],
                    "by_regime": res["by_regime"], "exit_reasons": res["exit_reasons"]})
    payload = {"start": body.start.isoformat(), "end": body.end.isoformat(), "capital": body.capital, "results": out,
               "warnings": sorted(set(warnings)), "price_quality": "reconstructed"}
    if body.save_as:
        sr = SavedResult(kind="backtest_comparison", name=body.save_as, config=clean(body.model_dump()),
                         result=clean(payload))
        db.add(sr)
        db.commit()
        payload["saved_id"] = sr.id
    return clean(payload)


@router.post("/optimize")
def optimize_ep(body: OptimizeIn, st: AppState = Depends(get_state), db=Depends(get_db)):
    if body.objective not in OBJECTIVES:
        raise HTTPException(400, f"objective must be one of {OBJECTIVES}")
    from ..backtest.optimize import combos as _combos
    check_period(body.start, body.end)
    check_combos(len(_combos(body.grid)))
    rule = normalize_rule(body.rule)
    series, cfg, warnings = _prepare(st, rule["symbol"], body)
    if body.mode == "split":
        res = optimize(series, rule, cfg, body.grid, body.start, body.end, body.objective, body.is_fraction)
    else:
        res = walk_forward(series, rule, cfg, body.grid, body.start, body.end, body.train_days, body.test_days,
                           body.objective)
    res["mode"] = body.mode
    res["warnings"] = warnings
    res["rule"] = rule
    if body.save_as:
        sr = SavedResult(kind="optimization", name=body.save_as, config=clean(body.model_dump()), result=clean(res))
        db.add(sr)
        db.commit()
        res["saved_id"] = sr.id
    return clean(res)
