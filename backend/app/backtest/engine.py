"""Systematic options backtest engine (daily, end-of-day decisions).

Timing and look-ahead
---------------------
Decisions on day t (exits, then entries) use only the close of day t and
indicators computed from data <= t. Fills happen at day t's close using
reconstructed prices. Profit targets and stops are therefore checked once a
day at the close (intraday touches are not modelled).

Prices
------
Every option price is RECONSTRUCTED (see backtest/data.py): pricing model at
the historical close, the IV proxy plus put skew, the rate series and a
constant dividend yield. Fills: buy at mid + half-spread, sell at mid -
half-spread, where full spread = max(min_spread, spread_pct x mid).
Expiration: options settle at intrinsic value on the last trading day on or
before expiration (cash-equivalent to exercise/assignment and immediate
liquidation of delivered shares); no spread or commission at settlement.

Covered calls (hold_shares): 100 shares per contract are bought at the entry
close and sold at the exit close, which is economically identical to holding
them continuously between consecutive trades when stock commissions are zero.
Dividends on held shares accrue daily at the constant yield.

Capital
-------
Idle cash (including cash held as put collateral) earns the risk-free rate
daily when cash_interest is on, so Sharpe/Sortino excess returns are fair.
Collateral is computed with the strategy margin module at entry and held
constant for the life of the trade. An entry is skipped if cash after the
trade minus total collateral would be negative, or if total buying-power use
would exceed max_exposure_pct x equity.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from ..pricing import engine as pe
from ..simulation.calendar import last_trading_day_on_or_before
from ..strategy.analytics import worst_case
from ..strategy.legs import Leg
from ..strategy.margin import strategy_requirement
from ..strategy.templates import standard_strike_step
from .data import Series, iv_rank, regime_labels, sma, surface_iv
from .metrics import histogram, monthly_returns, summarize
from .rules import normalize_rule


@dataclass
class BTConfig:
    capital: float = 100000.0
    model: str = "baw"
    div_yield: float = 0.0
    skew: float = 0.10
    commission_per_contract: float = 0.65
    fee_per_contract: float = 0.03
    commission_per_order: float = 0.0
    spread_pct: float = 0.04
    min_spread: float = 0.05
    short_put_mode: str = "cash_secured"
    regime_lookback: int = 63
    cash_interest: bool = True   # idle cash and cash collateral earn the risk-free rate (daily accrual)

    @classmethod
    def from_dict(cls, d: dict | None) -> "BTConfig":
        d = d or {}
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# ------------------------------------------------------------- expirations --
def expirations_between(start: date, end: date, cycle: str) -> list[date]:
    """Standard listed expirations, moved to the previous trading day when the Friday is a holiday."""
    out = []
    if cycle == "weekly":
        d = start + timedelta(days=(4 - start.weekday()) % 7)
        while d <= end:
            out.append(last_trading_day_on_or_before(d))
            d += timedelta(days=7)
    else:
        y, m = start.year, start.month
        while date(y, m, 1) <= end:
            first = date(y, m, 1)
            third_friday = first + timedelta(days=(4 - first.weekday()) % 7 + 14)
            out.append(last_trading_day_on_or_before(third_friday))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return sorted(set(e for e in out if e >= start))


def pick_expiration(expiries: list[date], today: date, dte: dict) -> date | None:
    cands = [e for e in expiries if dte["min"] <= (e - today).days <= dte["max"]]
    if not cands:
        return None
    return min(cands, key=lambda e: (abs((e - today).days - dte["target"]), e))


# ---------------------------------------------------------------- helpers --
def half_spread(price, cfg: BTConfig):
    return np.maximum(cfg.min_spread, cfg.spread_pct * np.asarray(price, float)) / 2.0


def strike_grid(S: float) -> np.ndarray:
    step = standard_strike_step(S)
    n = int(math.ceil(0.5 * S / step))
    lo = max(step, math.floor(S / step) * step - n * step)
    return np.arange(lo, S * 1.5 + step, step)


@dataclass
class Trade:
    id: int
    entry_idx: int
    exit_idx: int
    entry_date: date
    exit_date: date
    expiration: date
    contracts: int
    legs: list[dict]
    entry_cash: float          # cash paid at entry incl. costs (negative = received)
    exit_cash: float           # cash received at exit incl. costs and dividends
    values: np.ndarray         # mid value of the position for days entry_idx..exit_idx-1
    bp_effect: float
    requirement: float
    pnl: float
    reason: str
    premium: float
    iv_entry: float
    underlying_entry: float
    underlying_exit: float
    max_adverse: float
    regime: str
    extra: dict = field(default_factory=dict)

    def value_at(self, i: int) -> float:
        if self.entry_idx <= i < self.exit_idx:
            return float(self.values[i - self.entry_idx])
        return 0.0

    def to_dict(self) -> dict:
        return {"id": self.id, "entry_date": self.entry_date.isoformat(), "exit_date": self.exit_date.isoformat(),
                "expiration": self.expiration.isoformat(), "contracts": self.contracts, "legs": self.legs,
                "entry_cash": self.entry_cash, "exit_cash": self.exit_cash, "pnl": self.pnl, "reason": self.reason,
                "premium": self.premium, "iv_entry": self.iv_entry, "underlying_entry": self.underlying_entry,
                "underlying_exit": self.underlying_exit, "holding_days": (self.exit_date - self.entry_date).days,
                "max_adverse_excursion": self.max_adverse, "requirement": self.requirement,
                "bp_effect": self.bp_effect, "regime_at_entry": self.regime,
                "return_on_capital": self.pnl / self.bp_effect if self.bp_effect > 0 else None,
                "price_quality": "reconstructed", **self.extra}


# ----------------------------------------------------------------- engine --
class Backtester:
    def __init__(self, series: Series, rule: dict, cfg: BTConfig):
        self.s = series
        self.rule = normalize_rule(rule)
        self.cfg = cfg
        self.regimes = regime_labels(series.close, cfg.regime_lookback)

    # strike selection ----------------------------------------------------
    def _select_strikes(self, i: int, exp: date) -> tuple[list[float] | None, str | None]:
        S, d = float(self.s.close[i]), self.s.dates[i]
        T = (exp - d).days / 365.0
        r, q, iv = float(self.s.rate[i]), self.cfg.div_yield, float(self.s.iv[i])
        grid = strike_grid(S)
        strikes: list[float] = []
        for li, l in enumerate(self.rule["legs"]):
            sel, is_call = l["select"], l["option_type"] == "call"
            m = sel["method"]
            if m == "atm":
                k = float(grid[np.argmin(np.abs(grid - S))])
            elif m == "pct_otm":
                tgt = S * (1 + sel["value"]) if is_call else S * (1 - sel["value"])
                k = float(grid[np.argmin(np.abs(grid - tgt))])
            elif m == "offset":
                base = strikes[sel["from"]]
                w = abs(float(sel["width"])) * (1 if float(sel["width"]) > 0 else -1)
                tgt = base + w if is_call else base - w
                k = float(grid[np.argmin(np.abs(grid - tgt))])
                if k == base:
                    step = standard_strike_step(S)
                    k = base + (step if (is_call == (w > 0)) else -step)
            else:  # delta
                sig = np.array([surface_iv(iv, self.cfg.skew, S, K, T) for K in grid])
                dl = np.abs(pe.greeks(self.cfg.model, S, grid, T, r, q, sig, is_call)["delta"])
                ok = (dl >= sel["min"]) & (dl <= sel["max"])
                if not ok.any():
                    return None, "no_strike_in_delta_band"
                cand = np.where(ok)[0]
                k = float(grid[cand[np.argmin(np.abs(dl[cand] - sel["target"]))]])
            if k <= 0:
                return None, "invalid_strike"
            strikes.append(k)
        return strikes, None

    # trade construction ----------------------------------------------------
    def _build(self, tid: int, i: int, i_end: int, exp: date, equity: float, cash: float, used_bp: float,
               req_open: float):
        s, cfg, rule = self.s, self.cfg, self.rule
        strikes, why = self._select_strikes(i, exp)
        if strikes is None:
            return None, why
        exp_idx = s.index_on_or_before(last_trading_day_on_or_before(exp))
        j_last = min(exp_idx, i_end)
        js = np.arange(i, j_last + 1)
        dates = [s.dates[j] for j in js]
        S = s.close[js]
        T = np.array([max((exp - d).days, 0) / 365.0 for d in dates])
        r = s.rate[js]
        iv = s.iv[js]
        if not np.isfinite(iv).all():
            iv = np.where(np.isfinite(iv), iv, np.nanmean(iv[np.isfinite(iv)]) if np.isfinite(iv).any() else 0.2)
        mids, half0, units = [], [], []
        for k, l in zip(strikes, rule["legs"]):
            is_call = l["option_type"] == "call"
            sig = np.array([surface_iv(a, cfg.skew, sp, k, max(t, 1e-6)) for a, sp, t in zip(iv, S, T)])
            p = np.asarray(pe.price(cfg.model, S, k, T, r, cfg.div_yield, sig, is_call), float)
            if exp_idx <= j_last:  # settle on the expiration trading day at intrinsic
                p[-1] = max(S[-1] - k, 0.0) if is_call else max(k - S[-1], 0.0)
            mids.append(p)
            units.append((1 if l["side"] == "buy" else -1) * l["ratio"] * 100.0)
        mids = np.array(mids)  # legs x days
        units = np.array(units)
        hs0 = half_spread(mids[:, 0], cfg)
        if np.any(mids[:, 0] <= 0):
            return None, "zero_premium_leg"
        fills0 = mids[:, 0] + np.sign(units) * hs0          # buy at ask, sell at bid
        fills0 = np.maximum(fills0, 0.0)
        opt_cost_pc = float((units * fills0).sum())        # per contract, >0 debit
        n_opt = sum(l["ratio"] for l in rule["legs"])
        stock_pc = 100.0 * S[0] if rule["hold_shares"] else 0.0
        # risk per contract for sizing / collateral
        legs_pc = [Leg(kind="option", option_type=l["option_type"], side=l["side"], quantity=l["ratio"],
                       strike=k, expiration=exp, entry_price=float(f), iv=float(iv[0]), symbol=rule["symbol"])
                   for l, k, f in zip(rule["legs"], strikes, fills0)]
        if rule["hold_shares"]:
            legs_pc.append(Leg(kind="stock", side="buy", quantity=100 * max(l["ratio"] for l in rule["legs"]),
                               entry_price=float(S[0]), symbol=rule["symbol"]))
        req_pc = strategy_requirement(legs_pc, float(S[0]), [float(x) for x in mids[:, 0]] +
                                      ([float(S[0])] if rule["hold_shares"] else []), cfg.short_put_mode)["requirement"]
        costs_pc = n_opt * (cfg.commission_per_contract + cfg.fee_per_contract)
        bp_pc = req_pc + opt_cost_pc + stock_pc + costs_pc
        ml, unlimited, _ = worst_case(legs_pc, float(S[0]), dates[0], float(r[0]), cfg.div_yield, cfg.model)
        risk_pc = abs(ml) + costs_pc if (ml is not None and not unlimited) else bp_pc
        sz = rule["sizing"]
        if sz["method"] == "fixed":
            n = int(sz.get("contracts", 1))
        elif sz["method"] == "risk_pct":
            n = int(math.floor(sz["pct"] * equity / max(risk_pc, 1e-9)))
        else:
            n = int(math.floor(sz["pct"] * equity / max(bp_pc, 1e-9)))
        if n < 1:
            return None, "size_below_one_contract"
        bp = bp_pc * n
        entry_cash = (opt_cost_pc + stock_pc) * n + costs_pc * n + cfg.commission_per_order
        if cash - entry_cash - req_open - req_pc * n < -1e-6:
            return None, "insufficient_buying_power"
        if used_bp + bp > rule["max_exposure_pct"] * equity + 1e-6:
            return None, "max_exposure"
        # daily mid value of the position and P&L marks
        stock_val = (100.0 * S * max(l["ratio"] for l in rule["legs"])) if rule["hold_shares"] else 0.0
        shares = 100.0 * max(l["ratio"] for l in rule["legs"]) * n if rule["hold_shares"] else 0.0
        V = n * (units[:, None] * mids).sum(axis=0) + (stock_val * n if rule["hold_shares"] else 0.0)
        div_cum = np.concatenate([[0.0], np.cumsum(shares * S[1:] * cfg.div_yield / 252.0)]) if shares else np.zeros(len(js))
        mark = V + div_cum - entry_cash
        premium = abs(opt_cost_pc) * n
        ex = rule["exit"]
        reason, k_exit = None, len(js) - 1
        for k in range(1, len(js)):
            j = js[k]
            if j == exp_idx:
                reason, k_exit = "expiration", k
                break
            if ex.get("stop_loss_pct") is not None and mark[k] <= -ex["stop_loss_pct"] * premium:
                reason, k_exit = "stop_loss", k
                break
            if ex.get("profit_target_pct") is not None and mark[k] >= ex["profit_target_pct"] * premium:
                reason, k_exit = "profit_target", k
                break
            if ex.get("max_hold_days") is not None and (dates[k] - dates[0]).days >= ex["max_hold_days"]:
                reason, k_exit = "max_hold_days", k
                break
            if ex.get("exit_dte") is not None and (exp - dates[k]).days <= ex["exit_dte"]:
                reason, k_exit = "exit_dte", k
                break
        if reason is None:
            reason = "expiration" if js[k_exit] == exp_idx else "end_of_period"
        p_exit = mids[:, k_exit]
        if reason == "expiration":
            opt_exit = float((units * p_exit).sum()) * n
            exit_costs = 0.0
        else:
            hs = half_spread(p_exit, cfg)
            fills = np.maximum(p_exit - np.sign(units) * hs, 0.0)   # sell longs at bid, buy shorts at ask
            opt_exit = float((units * fills).sum()) * n
            exit_costs = costs_pc * n + cfg.commission_per_order
        exit_cash = opt_exit + (shares * S[k_exit]) + div_cum[k_exit] - exit_costs
        pnl = exit_cash - entry_cash
        leg_rows = [{"option_type": l["option_type"], "side": l["side"], "ratio": l["ratio"], "strike": k,
                     "entry_mid": float(mids[li, 0]), "entry_fill": float(fills0[li]),
                     "exit_price": float(p_exit[li]), "entry_iv": float(surface_iv(iv[0], cfg.skew, S[0], k, T[0]))}
                    for li, (l, k) in enumerate(zip(rule["legs"], strikes))]
        t = Trade(id=tid, entry_idx=int(i), exit_idx=int(js[k_exit]), entry_date=dates[0], exit_date=dates[k_exit],
                  expiration=exp, contracts=n, legs=leg_rows, entry_cash=float(entry_cash), exit_cash=float(exit_cash),
                  values=V[:k_exit] + div_cum[:k_exit], bp_effect=float(bp), requirement=float(req_pc * n),
                  pnl=float(pnl), reason=reason, premium=float(premium), iv_entry=float(iv[0]),
                  underlying_entry=float(S[0]), underlying_exit=float(S[k_exit]),
                  max_adverse=float(min(0.0, mark[:k_exit + 1].min())), regime=self.regimes[i],
                  extra={"net_premium_type": "credit" if opt_cost_pc < 0 else "debit", "shares": shares})
        return t, None

    # entry schedule ----------------------------------------------------------
    def _is_entry_day(self, i: int, i_start: int) -> bool:
        e, d = self.rule["entry"], self.s.dates[i]
        f = e["frequency"]
        if f == "daily":
            return True
        if f == "every_n":
            return (i - i_start) % max(int(e["every_n"]), 1) == 0
        prev = self.s.dates[i - 1] if i > 0 else None
        if f == "monthly":
            return prev is None or prev.month != d.month
        # weekly: first trading day on/after the chosen weekday in each ISO week
        wd = int(e.get("weekday", 0))
        if d.weekday() < wd:
            return False
        return prev is None or prev.isocalendar()[1] != d.isocalendar()[1] or prev.weekday() < wd

    def _filters(self, i: int) -> str | None:
        e, s = self.rule["entry"], self.s
        iv = s.iv[i]
        if not np.isfinite(iv):
            return "iv_unavailable"
        if e.get("iv_min") is not None and iv < e["iv_min"]:
            return "iv_below_min"
        if e.get("iv_max") is not None and iv > e["iv_max"]:
            return "iv_above_max"
        if e.get("iv_rank_min") is not None or e.get("iv_rank_max") is not None:
            rk = iv_rank(s.iv, i, int(e.get("iv_rank_lookback", 252)))
            if rk is None:
                return "iv_rank_unavailable"
            if e.get("iv_rank_min") is not None and rk < e["iv_rank_min"]:
                return "iv_rank_below_min"
            if e.get("iv_rank_max") is not None and rk > e["iv_rank_max"]:
                return "iv_rank_above_max"
        if e.get("trend"):
            m = sma(s.close, i, int(e.get("sma_days", 50)))
            if m is None:
                return "sma_unavailable"
            if e["trend"] == "above_sma" and s.close[i] <= m:
                return "trend_filter"
            if e["trend"] == "below_sma" and s.close[i] >= m:
                return "trend_filter"
        return None

    # main loop -------------------------------------------------------------------
    def run(self, start: date, end: date, rf_for_ratios: float | None = None) -> dict:
        s, cfg, rule = self.s, self.cfg, self.rule
        i_start = next((i for i, d in enumerate(s.dates) if d >= start), None)
        i_end = s.index_on_or_before(end)
        if i_start is None or i_end < 0 or i_end <= i_start:
            raise ValueError("no price data inside the selected period")
        expiries = expirations_between(s.dates[i_start], s.dates[i_end] + timedelta(days=rule["dte"]["max"] + 10),
                                       rule["expiry_cycle"])
        cash = cfg.capital
        open_trades: list[Trade] = []
        exits_at = defaultdict(list)
        trades: list[Trade] = []
        skips = Counter()
        last_exit = -10 ** 9
        n = i_end - i_start + 1
        equity = np.zeros(n)
        used = np.zeros(n)
        in_mkt = np.zeros(n, bool)
        interest = 0.0
        for i in range(i_start, i_end + 1):
            if cfg.cash_interest and i > i_start and cash > 0:
                accr = cash * float(s.rate[i - 1]) / 252.0
                cash += accr
                interest += accr
            for t in exits_at.pop(i, []):
                cash += t.exit_cash
                open_trades.remove(t)
                last_exit = i
            if self._is_entry_day(i, i_start) and i < i_end:
                why = None
                if len(open_trades) >= rule["entry"]["max_open"]:
                    why = "max_open_positions"
                elif i - last_exit < int(rule["entry"]["cooldown_days"]):
                    why = "cooldown"
                else:
                    why = self._filters(i)
                if why is None:
                    exp = pick_expiration(expiries, s.dates[i], rule["dte"])
                    if exp is None:
                        why = "no_expiration_in_dte_range"
                    else:
                        eq_now = cash + sum(t.value_at(i) for t in open_trades)
                        used_now = sum(t.bp_effect for t in open_trades)
                        req_now = sum(t.requirement for t in open_trades)
                        t, why = self._build(len(trades) + 1, i, i_end, exp, eq_now, cash, used_now, req_now)
                        if t is not None:
                            cash -= t.entry_cash
                            open_trades.append(t)
                            trades.append(t)
                            exits_at[t.exit_idx].append(t)
                if why:
                    skips[why] += 1
            k = i - i_start
            equity[k] = cash + sum(t.value_at(i) for t in open_trades)
            used[k] = sum(t.bp_effect for t in open_trades)
            in_mkt[k] = bool(open_trades)
        dates = s.dates[i_start:i_end + 1]
        rf = float(np.mean(s.rate[i_start:i_end + 1])) if rf_for_ratios is None else rf_for_ratios
        tds = [t.to_dict() for t in trades]
        perf = summarize(dates, equity, cfg.capital, rf, tds, used, in_mkt)
        # Separate what the options did from interest earned on idle cash
        perf["options_pnl"] = float(sum(t.pnl for t in trades))
        perf["interest_pnl"] = float(interest)
        perf["return_on_capital"] = (perf["options_pnl"] / perf["avg_capital_in_use"]) if perf["avg_capital_in_use"] else None
        # benchmark: buy-and-hold underlying with the same capital (price only)
        bh = cfg.capital * s.close[i_start:i_end + 1] / s.close[i_start]
        bench = summarize(dates, bh, cfg.capital, rf, [], np.full(n, cfg.capital), np.ones(n, bool))
        # regimes
        reg = self.regimes[i_start:i_end + 1]
        eq_full = np.concatenate([[cfg.capital], equity])
        dr = eq_full[1:] / eq_full[:-1] - 1
        und = s.close[i_start:i_end + 1]
        und_r = np.concatenate([[0.0], und[1:] / und[:-1] - 1])
        by_regime = {}
        for g in ("bull", "sideways", "bear"):
            m = np.array([x == g for x in reg])
            tr = [t for t in tds if t["regime_at_entry"] == g]
            days = int(m.sum())
            gr = float(np.prod(1 + dr[m]) - 1) if days else None
            by_regime[g] = {"days": days, "strategy_return": gr,
                            "strategy_annualized": ((1 + gr) ** (252 / days) - 1) if days and gr is not None and gr > -1 else None,
                            "underlying_return": float(np.prod(1 + und_r[m]) - 1) if days else None,
                            "pnl": float(np.sum(np.diff(eq_full)[m])) if days else 0.0,
                            "trades": len(tr),
                            "win_rate": (sum(1 for t in tr if t["pnl"] > 0) / len(tr)) if tr else None,
                            "avg_pnl": float(np.mean([t["pnl"] for t in tr])) if tr else None}
        reasons = Counter(t["reason"] for t in tds)
        return {
            "rule": rule, "config": cfg.__dict__, "start": dates[0].isoformat(), "end": dates[-1].isoformat(),
            "dates": [d.isoformat() for d in dates], "equity": equity.round(2).tolist(),
            "benchmark_equity": bh.round(2).tolist(),
            "drawdown": (eq_full / np.maximum.accumulate(eq_full) - 1)[1:].round(5).tolist(),
            "capital_used": used.round(2).tolist(), "underlying": und.round(4).tolist(),
            "iv_proxy": [None if not np.isfinite(x) else round(float(x), 4) for x in s.iv[i_start:i_end + 1]],
            "metrics": perf, "benchmark": {k: bench[k] for k in ("total_return", "annualized_return", "sharpe",
                                                                  "sortino", "max_drawdown", "annualized_volatility")},
            "monthly_returns": monthly_returns(dates, equity, cfg.capital), "by_regime": by_regime,
            "trades": tds, "trade_pnl_histogram": histogram([t["pnl"] for t in tds]),
            "exit_reasons": dict(reasons), "skipped_entries": dict(skips),
            "risk_free_rate_used": rf, "sources": s.sources, "cash_interest_earned": interest,
            # every trade is closed by the end date, so this must be ~0 (accounting check)
            "identity_check": float(equity[-1] - (cfg.capital + sum(t.pnl for t in trades) + interest)),
            "price_quality": "reconstructed",
            "disclaimer": ("Option prices are RECONSTRUCTED from historical underlying closes with a pricing model and "
                           "an implied-volatility proxy; they are not actual historical option quotes or fills. "
                           "Decisions and fills at daily closes."),
        }


def run_backtest(series: Series, rule: dict, cfg: BTConfig | dict, start: date, end: date) -> dict:
    cfg = cfg if isinstance(cfg, BTConfig) else BTConfig.from_dict(cfg)
    return Backtester(series, rule, cfg).run(start, end)
