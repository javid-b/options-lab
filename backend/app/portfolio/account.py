"""Virtual account engine: order execution, costs, margin checks, closing,
rolling, expiration / exercise / assignment and mark-to-market.

Accounting identity (enforced by tests):
    equity = cash + sum(units x mark)
           = starting_capital + realized P&L (net of all costs) + unrealized P&L
"""
from __future__ import annotations

import math
from datetime import date

from sqlalchemy import select

from ..db import Account, JournalEntry, PositionLeg, Strategy, Trade
from ..strategy.analytics import analyze, worst_case
from ..strategy.legs import Leg, entry_cost, position_greeks, year_fraction
from ..strategy.margin import strategy_requirement
from ..simulation.calendar import last_trading_day_on_or_before
from .context import MarketContext, OptionPx


class OrderRejected(Exception):
    def __init__(self, message, details=None):
        super().__init__(message)
        self.details = details or {}


def pos_to_leg(p: PositionLeg) -> Leg:
    return Leg(kind=p.kind, option_type=p.option_type, side=p.side, quantity=p.quantity, strike=p.strike,
               expiration=p.expiration, entry_price=p.entry_price, iv=p.entry_iv, multiplier=p.multiplier,
               symbol=p.symbol, contract_symbol=p.contract_symbol, meta={"id": p.id})


def _leg_desc(p, quantity=None) -> dict:
    """Identifies the contract in settlement / exercise events (shown in session event lists)."""
    return {"leg_id": p.id, "symbol": p.symbol, "side": p.side, "option_type": p.option_type, "strike": p.strike,
            "expiration": p.expiration.isoformat() if hasattr(p.expiration, "isoformat") else p.expiration,
            "quantity": quantity if quantity is not None else p.quantity}


class AccountService:
    def __init__(self, db, settings: dict, context_for):
        self.db = db
        self.settings = settings
        self.exec = settings["execution"]
        self.context_for = context_for  # Callable[[Account], MarketContext]

    # ------------------------------------------------------------ accounts --
    def create_account(self, name, starting_capital=None, kind="paper", acct_settings=None, clock=None,
                       parent_id=None) -> Account:
        d = self.settings["account_defaults"]
        cap = float(starting_capital if starting_capital is not None else d["starting_capital"])
        if cap <= 0:
            raise ValueError("starting capital must be positive")
        s = {k: d.get(k) for k in ("allow_naked_calls", "short_put_mode", "allow_constraint_override", "margin_mode")}
        s["margin_mode"] = s["margin_mode"] or "reg_t_strategy"
        s.update(acct_settings or {})
        a = Account(name=name, kind=kind, starting_capital=cap, cash=cap, settings=s, clock_date=clock,
                    parent_account_id=parent_id)
        self.db.add(a)
        self.db.commit()
        return a

    def today(self, account: Account) -> date:
        return account.clock_date if account.kind == "simulation" and account.clock_date else date.today()

    # ------------------------------------------------------------- pricing --
    def fill_price(self, side: str, px: OptionPx) -> tuple[float, float]:
        """Execution price for a 'buy' or 'sell' and slippage cost per share vs mid."""
        tick = self.exec["tick_size"]
        extra = self.exec["extra_slippage_ticks"] * tick
        if self.exec["fill_model"] == "mid_slippage":
            half = max((px.ask - px.bid) / 2, 0)
            pct = self.exec["slippage_pct_of_half_spread"]
            raw = px.mid + pct * half + extra if side == "buy" else px.mid - pct * half - extra
        else:
            raw = px.ask + extra if side == "buy" else px.bid - extra
        if side == "buy":
            price = math.ceil(raw / tick - 1e-9) * tick
        else:
            price = max(0.0, math.floor(raw / tick + 1e-9) * tick)
        price = round(price, 6)
        return price, abs(price - px.mid)

    def costs(self, kind: str, qty: float) -> tuple[float, float]:
        if kind == "stock":
            return self.exec["commission_per_share"] * qty, 0.0
        return self.exec["commission_per_contract"] * qty, self.exec["regulatory_fee_per_contract"] * qty

    def _quote_leg(self, ctx: MarketContext, leg: Leg, side: str):
        if leg.kind == "stock":
            S, quality = ctx.spot(leg.symbol)
            tick = self.exec["tick_size"]
            extra = self.exec["extra_slippage_ticks"] * tick
            price = S + extra if side == "buy" else S - extra
            return round(price, 4), abs(price - S), {"source": "spot", "quality": quality, "iv": None,
                                                     "mid": S, "bid": None, "ask": None}
        px = ctx.option_quote(leg.symbol, leg.option_type, leg.strike, leg.expiration, ref_iv=leg.iv)
        price, slip = self.fill_price(side, px)
        info = {"source": ("ask" if side == "buy" else "bid") if (px.source == "market" and
                                                                     self.exec["fill_model"] == "natural")
                else f"{px.source}:{self.exec['fill_model']}", "quality": px.quality, "iv": px.iv,
                "mid": px.mid, "bid": px.bid, "ask": px.ask, "contract_symbol": px.contract_symbol,
                "multiplier": px.multiplier}
        return price, slip, info

    # --------------------------------------------------------- requirements --
    def strategy_legs(self, strat: Strategy) -> list[Leg]:
        return [pos_to_leg(p) for p in strat.legs if p.status == "open" and p.quantity > 0]

    def requirement_for(self, account: Account, legs: list[Leg], ctx: MarketContext) -> dict:
        if not legs:
            return {"requirement": 0.0, "items": [], "naked_calls": False}
        S = ctx.spot(legs[0].symbol)[0]
        prices = []
        for l in legs:
            if l.kind == "option":
                prices.append(ctx.option_quote(l.symbol, l.option_type, l.strike, l.expiration, l.iv).mid)
            else:
                prices.append(S)
        return strategy_requirement(legs, S, prices, account.settings.get("short_put_mode", "cash_secured"))

    def open_strategies(self, account: Account) -> list[Strategy]:
        return list(self.db.scalars(select(Strategy).where(Strategy.account_id == account.id,
                                                           Strategy.status == "open")))

    def _marked(self, ctx: MarketContext, l: Leg) -> Leg:
        m = Leg.from_dict(l.to_dict())
        if l.kind == "option":
            px = ctx.option_quote(l.symbol, l.option_type, l.strike, l.expiration, l.iv)
            m.entry_price, m.iv = px.mid, (px.iv or l.iv)
        else:
            m.entry_price = ctx.spot(l.symbol)[0]
        return m

    def account_requirement(self, account: Account, ctx: MarketContext, extra_legs: list[Leg] | None = None,
                            extra_strategy_id: int | None = None) -> dict:
        """Total collateral under the account's margin mode (see portfolio/margin_modes.py)."""
        from .margin_modes import account_requirement
        groups: dict = {}

        def add(legs):
            if not legs:
                return
            sym = legs[0].symbol
            if sym not in groups:
                groups[sym] = {"S": ctx.spot(sym)[0], "q": ctx.dividend_yield(sym), "strategies": []}
            groups[sym]["strategies"].append([self._marked(ctx, l) for l in legs])
        for st in self.open_strategies(account):
            legs = self.strategy_legs(st)
            if extra_legs and extra_strategy_id == st.id:
                legs = legs + list(extra_legs)
            add(legs)
        if extra_legs and not extra_strategy_id:
            add(list(extra_legs))
        return account_requirement(account.settings.get("margin_mode", "reg_t_strategy"), groups, ctx.today, ctx.r,
                                   ctx.model, account.settings.get("short_put_mode", "cash_secured"))

    def limit_metrics(self, account: Account, ctx: MarketContext, extra_legs: list[Leg] | None = None,
                      extra_strategy_id: int | None = None, cash_effect: float = 0.0) -> dict:
        """Portfolio metrics used by risk limits, optionally including a prospective order."""
        pooled: dict[str, list[Leg]] = {}
        for st in self.open_strategies(account):
            for l in self.strategy_legs(st):
                pooled.setdefault(l.symbol, []).append(self._marked(ctx, l))
        for l in extra_legs or []:
            pooled.setdefault(l.symbol, []).append(self._marked(ctx, l))
        mv = sum(l.units * l.entry_price for legs in pooled.values() for l in legs)
        equity = account.cash + cash_effect + mv
        req = self.account_requirement(account, ctx, extra_legs, extra_strategy_id)
        eq = max(equity, 1e-9)
        m = {"equity": equity, "margin_utilization": req["total"] / eq, "max_concentration": 0.0,
             "max_underlying_loss_pct": 0.0, "dollar_delta": 0.0, "vega": 0.0, "short_contracts": 0,
             "by_underlying": {}}
        for sym, legs in pooled.items():
            S, q = ctx.spot(sym)[0], ctx.dividend_yield(sym)
            long_val = sum(l.units * l.entry_price for l in legs if l.units > 0)
            conc = (req["by_underlying"].get(sym, {}).get("requirement", 0.0) + long_val) / eq
            ml, unl, _ = worst_case(legs, S, ctx.today, ctx.r, q, ctx.model)
            g = position_greeks(legs, S, ctx.today, ctx.r, q, ctx.model)
            loss_pct = None if unl else abs(min(ml or 0.0, 0.0)) / eq
            m["by_underlying"][sym] = {"concentration": conc, "worst_loss_pct": loss_pct, "unlimited": unl,
                                       "dollar_delta": g["delta"] * S, "vega": g["vega"]}
            if conc > m["max_concentration"]:
                m["max_concentration"], m["max_concentration_symbol"] = conc, sym
            if unl:
                m["unlimited_loss_symbol"] = sym
            elif loss_pct is not None and loss_pct > m["max_underlying_loss_pct"]:
                m["max_underlying_loss_pct"], m["max_loss_symbol"] = loss_pct, sym
            m["dollar_delta"] += g["delta"] * S
            m["vega"] += g["vega"]
            m["short_contracts"] += int(sum(l.quantity for l in legs if l.kind == "option" and l.side == "sell"))
        m["dollar_delta_pct"] = abs(m["dollar_delta"]) / eq
        m["vega_pct"] = abs(m["vega"]) / eq
        return m

    def _limits_status(self, account, ctx, warnings) -> dict:
        from .limits import evaluate, limits_for
        lim = limits_for(account.settings)
        try:
            lm = self.limit_metrics(account, ctx)
        except Exception as e:
            warnings.append(f"risk-limit metrics unavailable ({e})")
            return {"enabled": bool(lim.get("enabled")), "rows": [], "limits": lim}
        return {"enabled": bool(lim.get("enabled")), "rows": evaluate(lm, lim), "limits": lim,
                "by_underlying": lm["by_underlying"]}

    def _pooled_naked(self, account: Account, ctx: MarketContext, symbol: str, extra: list[Leg] | None = None,
                      reduce_leg: tuple[int, float] | None = None) -> bool:
        """Would the account hold an uncovered short call on `symbol` (Reg-T pairing over ALL strategies)?"""
        legs = []
        for st in self.open_strategies(account):
            for l in self.strategy_legs(st):
                if l.symbol != symbol:
                    continue
                if reduce_leg and l.meta.get("id") == reduce_leg[0]:
                    l.quantity -= reduce_leg[1]
                    if l.quantity <= 1e-9:
                        continue
                legs.append(l)
        legs += [l for l in (extra or []) if l.symbol == symbol]
        if not legs:
            return False
        return strategy_requirement(legs, ctx.spot(symbol)[0], [l.entry_price for l in legs],
                                    account.settings.get("short_put_mode", "cash_secured"))["naked_calls"]

    def total_requirement(self, account: Account, ctx: MarketContext, exclude_strategy: int | None = None) -> float:
        tot = 0.0
        for s in self.open_strategies(account):
            if s.id == exclude_strategy:
                continue
            tot += self.requirement_for(account, self.strategy_legs(s), ctx)["requirement"]
        return tot

    # --------------------------------------------------------------- orders --
    def _validate_legs(self, legs: list[Leg], today: date):
        if not legs:
            raise OrderRejected("order has no legs")
        syms = {l.symbol.upper() for l in legs}
        if len(syms) != 1:
            raise OrderRejected("all legs of one strategy must share the same underlying")
        for l in legs:
            l.symbol = l.symbol.upper()
            if l.kind == "option" and l.expiration < today:
                raise OrderRejected(f"option {l.option_type} {l.strike} expired on {l.expiration}")

    def preview_order(self, account: Account, legs: list[Leg], acknowledge_unlimited=False, override=False,
                      strategy_id: int | None = None) -> dict:
        ctx = self.context_for(account)
        today = self.today(account)
        legs = [Leg.from_dict(l.to_dict()) for l in legs]
        self._validate_legs(legs, today)
        fills = []
        total_comm = total_fees = total_slip = 0.0
        for i, l in enumerate(legs):
            price, slip, info = self._quote_leg(ctx, l, l.side)
            if l.kind == "option" and info.get("multiplier"):
                l.multiplier = info["multiplier"]
            l.entry_price = price
            if info.get("iv"):
                l.iv = info["iv"]
            if info.get("contract_symbol"):
                l.contract_symbol = info["contract_symbol"]
            comm, fees = self.costs(l.kind, l.quantity)
            if i == 0:
                comm += self.exec["commission_per_order"]
            slip_cost = slip * l.quantity * l.multiplier
            total_comm += comm
            total_fees += fees
            total_slip += slip_cost
            fills.append({"leg": i, "price": price, "commission": comm, "fees": fees, "slippage_cost": slip_cost,
                          **info})
        S = ctx.spot(legs[0].symbol)[0]
        existing_strategy_legs = []
        if strategy_id:
            strat = self.db.get(Strategy, strategy_id)
            existing_strategy_legs = self.strategy_legs(strat)
        combined = existing_strategy_legs + legs
        req_new = self.requirement_for(account, combined, ctx)          # strategy-level detail (items, naked calls)
        acct_before = self.account_requirement(account, ctx)
        acct_after = self.account_requirement(account, ctx, legs, strategy_id)
        req_old = acct_before["total"]
        increment = acct_after["total"] - acct_before["total"]
        cash_effect = -entry_cost(legs) - total_comm - total_fees
        cash_after = account.cash + cash_effect
        bp_after = cash_after - acct_after["total"]
        q = ctx.dividend_yield(legs[0].symbol)
        bp_effect = increment + entry_cost(legs) + total_comm + total_fees
        analysis = analyze(legs, S, today, ctx.r, q, ctx.model, fees=total_comm + total_fees,
                           capital_required=max(bp_effect, 0.0) if not strategy_id else None)
        violations, warnings = [], []
        s = account.settings
        naked = req_new["naked_calls"]
        if s.get("margin_mode", "reg_t_strategy") != "reg_t_strategy":
            naked = self._pooled_naked(account, ctx, legs[0].symbol, legs)   # covering across strategies counts
        if naked and not s.get("allow_naked_calls"):
            violations.append({"code": "naked_call_not_permitted",
                               "message": "Uncovered short call(s): unlimited loss. Enable naked calls for this "
                                          "account in Settings or cover the call."})
        unlimited = analysis["unlimited_loss"]
        if s.get("margin_mode", "reg_t_strategy") != "reg_t_strategy":
            pooled = [self._marked(ctx, l) for st_ in self.open_strategies(account) for l in self.strategy_legs(st_)
                      if l.symbol == legs[0].symbol] + [self._marked(ctx, l) for l in legs]
            unlimited = worst_case(pooled, S, today, ctx.r, q, ctx.model)[1]
        if unlimited and not acknowledge_unlimited:
            violations.append({"code": "unlimited_loss_not_acknowledged",
                               "message": "This position has UNLIMITED loss potential. Tick the acknowledgement "
                                          "to proceed."})
        if bp_after < -1e-6:
            violations.append({"code": "insufficient_buying_power",
                               "message": f"Buying power after order would be {bp_after:,.2f}."})
        if any(f.get("quality") == "model" for f in fills):
            warnings.append("No two-sided market quote for at least one leg: fill uses a THEORETICAL price "
                            "with a modelled spread.")
        for f, l in zip(fills, legs):
            if l.kind == "option" and l.side == "sell" and f["price"] <= 0:
                warnings.append(f"Selling {l.option_type} {l.strike} for zero premium.")
            if f.get("bid") is not None and f.get("ask") and f.get("mid") and f["mid"] > 0:
                if (f["ask"] - f["bid"]) / f["mid"] > 0.10 and (f["ask"] - f["bid"]) > 0.05:
                    warnings.append(f"Wide bid/ask on {l.option_type} {l.strike} {l.expiration}: "
                                    f"{f['bid']:.2f}/{f['ask']:.2f}")
        for item in req_new["items"]:
            if item["type"] in ("naked_put", "cash_secured_put", "naked_call"):
                warnings.append(f"Assignment risk: short {legs[item['leg']].option_type} {legs[item['leg']].strike} "
                                f"may be assigned (American style). Requirement ${item['requirement']:,.0f}.")
        from .limits import evaluate, limits_for
        lim = limits_for(s)
        limit_rows = []
        if lim.get("enabled"):
            lm = self.limit_metrics(account, ctx, legs, strategy_id, cash_effect)
            limit_rows = evaluate(lm, lim)
            for r_ in limit_rows:
                if r_["breach"]:
                    val = "unlimited" if r_["value"] is None else (f"{r_['value']:.0f}" if r_["key"] == "max_short_option_contracts"
                                                                  else f"{r_['value']:.1%}")
                    violations.append({"code": "risk_limit_" + r_["key"],
                                       "message": f"Risk limit breached after this order: {r_['label']} {val} > limit "
                                                  f"{r_['limit'] if r_['key'] == 'max_short_option_contracts' else format(r_['limit'], '.0%')}"
                                                  f"{' (' + r_['detail'] + ')' if r_['detail'] else ''}."})
        can_override = bool(s.get("allow_constraint_override")) and override
        return {
            "legs": [l.to_dict() for l in legs], "fills": fills, "commission": total_comm, "fees": total_fees,
            "slippage_cost": total_slip, "cash_effect": cash_effect, "cash_after": cash_after,
            "requirement": {**req_new, "requirement": increment, "strategy_level_requirement": req_new["requirement"]},
            "existing_requirement": req_old, "account_requirement_after": acct_after["total"],
            "margin_mode": acct_after["mode"], "buying_power_after": bp_after,
            "buying_power_effect": bp_effect, "analysis": analysis, "violations": violations,
            "warnings": warnings, "accepted": (not violations) or can_override, "risk_limits": limit_rows,
            "override_used": bool(violations) and can_override, "underlying_price": S,
            "valuation_date": today.isoformat(), "context": ctx.kind,
        }

    def submit_order(self, account: Account, legs: list[Leg], name: str | None = None, template_id=None,
                     journal: dict | None = None, acknowledge_unlimited=False, override=False,
                     strategy_id: int | None = None) -> dict:
        pv = self.preview_order(account, legs, acknowledge_unlimited, override, strategy_id)
        if not pv["accepted"]:
            raise OrderRejected("; ".join(v["message"] for v in pv["violations"]), pv)
        today = self.today(account)
        filled = [Leg.from_dict(d) for d in pv["legs"]]
        if strategy_id:
            strat = self.db.get(Strategy, strategy_id)
            if strat.account_id != account.id or strat.status != "open":
                raise OrderRejected("strategy is not open in this account")
        else:
            a = pv["analysis"]
            snap = {k: a[k] for k in ("max_profit", "max_loss", "unlimited_profit", "unlimited_loss", "breakevens",
                                      "probability_of_profit", "expected_pnl", "net_premium", "capital_required",
                                      "return_on_capital", "reward_to_risk", "method")}
            snap.update({"underlying_price": pv["underlying_price"], "requirement": pv["requirement"]["requirement"],
                         "override_used": pv["override_used"], "violations": pv["violations"],
                         "pop_methodology": a["pop_methodology"]["description"]})
            strat = Strategy(account_id=account.id, name=name or (template_id or "Custom strategy"),
                             template_id=template_id, underlying=filled[0].symbol, opened_at=today,
                             entry_snapshot=snap)
            self.db.add(strat)
            self.db.flush()
        trades = []
        for l, f in zip(filled, pv["fills"]):
            pos = PositionLeg(kind=l.kind, option_type=l.option_type, side=l.side,
                              quantity=l.quantity, quantity_initial=l.quantity, strike=l.strike,
                              expiration=l.expiration, multiplier=l.multiplier, entry_price=l.entry_price,
                              entry_iv=l.iv, symbol=l.symbol, contract_symbol=l.contract_symbol, opened_at=today,
                              realized_pnl=-(f["commission"] + f["fees"]))
            strat.legs.append(pos)
            self.db.flush()
            action = ("BTO" if l.side == "buy" else "STO") if l.kind == "option" else ("BUY" if l.side == "buy" else "SELL")
            cf = -l.units * l.entry_price - f["commission"] - f["fees"]
            t = Trade(account_id=account.id, strategy_id=strat.id, leg_id=pos.id, trade_date=today, action=action,
                      kind=l.kind, symbol=l.symbol, option_type=l.option_type, strike=l.strike,
                      expiration=l.expiration, quantity=l.quantity, price=l.entry_price, multiplier=l.multiplier,
                      commission=f["commission"], fees=f["fees"], slippage_cost=f["slippage_cost"], cash_flow=cf,
                      realized_pnl=-(f["commission"] + f["fees"]), price_source=f["source"],
                      data_quality=f["quality"], note="override" if pv["override_used"] else "")
            self.db.add(t)
            trades.append(t)
        account.cash += pv["cash_effect"]
        if journal:
            self.db.add(JournalEntry(account_id=account.id, strategy_id=strat.id,
                                     **{k: v for k, v in journal.items() if k in (
                                         "reason", "market_expectation", "expected_holding_period", "expected_profit",
                                         "max_acceptable_loss")}))
        self.db.commit()
        return {"strategy_id": strat.id, "trade_ids": [t.id for t in trades], "preview": pv}

    # ------------------------------------------------------------- closing --
    def close_leg(self, account: Account, leg_id: int, quantity: float | None = None, override=False,
                  note="", _commit=True, _ctx=None, _keep_strategy_open=False) -> Trade:
        pos = self.db.get(PositionLeg, leg_id)
        if not pos or pos.strategy.account_id != account.id or pos.status != "open":
            raise OrderRejected("leg is not open in this account")
        qty = float(quantity) if quantity else pos.quantity
        if qty <= 0 or qty > pos.quantity + 1e-9:
            raise OrderRejected(f"can close between 0 and {pos.quantity}")
        ctx = _ctx or self.context_for(account)
        today = self.today(account)
        leg = pos_to_leg(pos)
        leg.quantity = qty
        side = "sell" if pos.side == "buy" else "buy"
        price, slip, info = self._quote_leg(ctx, leg, side)
        # Margin check on what remains of the strategy
        remaining = []
        for p in pos.strategy.legs:
            if p.status != "open":
                continue
            l2 = pos_to_leg(p)
            if p.id == pos.id:
                l2.quantity = p.quantity - qty
                if l2.quantity <= 1e-9:
                    continue
            remaining.append(l2)
        pooled_mode = account.settings.get("margin_mode", "reg_t_strategy") != "reg_t_strategy"
        if remaining or pooled_mode:
            naked = (self._pooled_naked(account, ctx, pos.symbol, None, (pos.id, qty)) if pooled_mode
                     else self.requirement_for(account, remaining, ctx)["naked_calls"])
            if naked and not account.settings.get("allow_naked_calls") and not (
                    override and account.settings.get("allow_constraint_override")):
                raise OrderRejected("Closing this leg would leave an uncovered short call (unlimited risk). "
                                    "Close the short call first or close the whole strategy.")
        comm, fees = self.costs(pos.kind, qty)
        comm += self.exec["commission_per_order"]
        sign = 1 if pos.side == "buy" else -1
        cf = sign * price * qty * pos.multiplier - comm - fees
        realized = sign * (price - pos.entry_price) * qty * pos.multiplier - comm - fees
        pos.quantity -= qty
        pos.realized_pnl += realized
        if pos.quantity <= 1e-9:
            pos.quantity = 0.0
            pos.status = "closed"
            pos.closed_at = today
        account.cash += cf
        action = ("STC" if pos.side == "buy" else "BTC") if pos.kind == "option" else ("SELL" if pos.side == "buy" else "BUY")
        t = Trade(account_id=account.id, strategy_id=pos.strategy_id, leg_id=pos.id, trade_date=today, action=action,
                  kind=pos.kind, symbol=pos.symbol, option_type=pos.option_type, strike=pos.strike,
                  expiration=pos.expiration, quantity=qty, price=price, multiplier=pos.multiplier, commission=comm,
                  fees=fees, slippage_cost=slip * qty * pos.multiplier, cash_flow=cf, realized_pnl=realized,
                  price_source=info["source"], data_quality=info["quality"], note=note)
        self.db.add(t)
        if not _keep_strategy_open:
            self._maybe_close_strategy(pos.strategy, today)
        if _commit:
            self.db.commit()
        return t

    def close_strategy(self, account: Account, strategy_id: int) -> list[Trade]:
        strat = self.db.get(Strategy, strategy_id)
        if not strat or strat.account_id != account.id:
            raise OrderRejected("strategy not found")
        ctx = self.context_for(account)
        # Close shorts first so no intermediate state is left naked
        legs = sorted([p for p in strat.legs if p.status == "open"], key=lambda p: (p.side != "sell", p.kind))
        trades = []
        for p in legs:
            trades.append(self.close_leg(account, p.id, override=True, _commit=False, _ctx=ctx,
                                         note="close strategy"))
        self.db.commit()
        return trades

    def roll_leg(self, account: Account, leg_id: int, new_expiration: date, new_strike: float | None = None,
                 quantity: float | None = None, acknowledge_unlimited=False) -> dict:
        pos = self.db.get(PositionLeg, leg_id)
        if not pos or pos.kind != "option" or pos.status != "open":
            raise OrderRejected("only open option legs can be rolled")
        qty = quantity or pos.quantity
        new_leg = Leg(kind="option", option_type=pos.option_type, side=pos.side, quantity=qty,
                      strike=new_strike or pos.strike, expiration=new_expiration, iv=pos.entry_iv,
                      symbol=pos.symbol, multiplier=pos.multiplier)
        strategy_id = pos.strategy_id
        # Preview the new leg as if the old one were already gone
        ctx = self.context_for(account)
        t_close = self.close_leg(account, leg_id, qty, override=True, note="roll", _commit=False, _ctx=ctx,
                                 _keep_strategy_open=True)
        try:
            res = self.submit_order(account, [new_leg], strategy_id=strategy_id,
                                    acknowledge_unlimited=acknowledge_unlimited)
        except OrderRejected:
            self.db.rollback()
            raise
        return {"closed_trade_id": t_close.id, **res}

    def _maybe_close_strategy(self, strat: Strategy, today: date):
        if all(p.status != "open" for p in strat.legs):
            strat.status = "closed"
            strat.closed_at = today

    # ---------------------------------------------------------- expiration --
    def _apply_stock(self, account, strat: Strategy, delta_shares: float, price: float, today: date, note: str):
        """Buy (+) or sell (-) shares inside a strategy at `price`, netting existing stock legs."""
        remaining = delta_shares
        for p in strat.legs:
            if p.kind != "stock" or p.status != "open" or remaining == 0:
                continue
            p_units = p.quantity if p.side == "buy" else -p.quantity
            if p_units * remaining < 0:  # opposite direction -> reduce
                n = min(abs(remaining), p.quantity)
                sign = 1 if p.side == "buy" else -1
                realized = sign * (price - p.entry_price) * n
                p.quantity -= n
                p.realized_pnl += realized
                remaining += n if remaining < 0 else -n
                if p.quantity <= 1e-9:
                    p.quantity, p.status, p.closed_at = 0.0, "closed", today
                self.db.add(Trade(account_id=account.id, strategy_id=strat.id, leg_id=p.id, trade_date=today,
                                  action="SELL" if sign > 0 else "BUY", kind="stock", symbol=p.symbol, quantity=n,
                                  price=price, multiplier=1, cash_flow=sign * price * n, realized_pnl=realized,
                                  price_source="settlement", data_quality="settlement", note=note))
                account.cash += sign * price * n
        if abs(remaining) > 1e-9:
            side = "buy" if remaining > 0 else "sell"
            n = abs(remaining)
            existing = next((p for p in strat.legs if p.kind == "stock" and p.status == "open" and p.side == side), None)
            if existing:
                tot = existing.quantity + n
                existing.entry_price = (existing.entry_price * existing.quantity + price * n) / tot
                existing.quantity = tot
                leg_id = existing.id
            else:
                p = PositionLeg(kind="stock", option_type=None, side=side, quantity=n,
                                quantity_initial=n, multiplier=1.0, entry_price=price, symbol=strat.underlying,
                                opened_at=today)
                strat.legs.append(p)
                self.db.flush()
                leg_id = p.id
            sign = 1 if side == "buy" else -1
            account.cash += -sign * price * n
            self.db.add(Trade(account_id=account.id, strategy_id=strat.id, leg_id=leg_id, trade_date=today,
                              action="BUY" if side == "buy" else "SELL", kind="stock", symbol=strat.underlying,
                              quantity=n, price=price, multiplier=1, cash_flow=-sign * price * n,
                              price_source="settlement", data_quality="settlement", note=note))

    def _exercise_leg(self, account, strat, p: PositionLeg, S: float, day: date, source: str,
                      reason: str = "") -> dict:
        """Exercise (long) or assignment (short) of an option leg at underlying price S with share delivery.
        Booked as: option closed at intrinsic value + shares bought/sold at S (cash-equivalent to the strike)."""
        intrinsic = max(S - p.strike, 0.0) if p.option_type == "call" else max(p.strike - S, 0.0)
        sign = 1 if p.side == "buy" else -1
        n = p.quantity
        shares = n * p.multiplier
        realized = sign * (intrinsic - p.entry_price) * shares
        account.cash += sign * intrinsic * shares
        p.realized_pnl += realized
        status = "exercised" if p.side == "buy" else "assigned"
        early = source != "intrinsic_at_expiry"
        p.quantity, p.status, p.closed_at = 0.0, status, day
        if p.option_type == "call":
            delta_sh = shares if p.side == "buy" else -shares
        else:
            delta_sh = -shares if p.side == "buy" else shares
        self.db.add(Trade(account_id=account.id, strategy_id=strat.id, leg_id=p.id, trade_date=day,
                          action="EXERCISE" if p.side == "buy" else "ASSIGN", kind="option",
                          symbol=p.symbol, option_type=p.option_type, strike=p.strike,
                          expiration=p.expiration, quantity=n, price=intrinsic, multiplier=p.multiplier,
                          cash_flow=sign * intrinsic * shares, realized_pnl=realized,
                          price_source=source, data_quality="settlement",
                          note=(f"EARLY {status} ({reason}); " if early else "") +
                               f"underlying {S:.2f}; {'+' if delta_sh > 0 else ''}{delta_sh:.0f} shares at strike {p.strike}"))
        self._apply_stock(account, strat, delta_sh, S, day,
                          note=f"{'early ' if early else ''}{status} {p.option_type} {p.strike} (underlying {S:.2f})")
        return {**_leg_desc(p, n), "event": ("early_" if early else "") + status, "settlement": S, "shares": delta_sh,
                "reason": reason}

    def pay_dividends(self, account: Account, day: date, dividends: dict[str, float]) -> list[dict]:
        """Cash dividends on the ex-date to stock positions held at the previous close
        (long receives, short pays)."""
        events = []
        if not dividends:
            return events
        for strat in self.open_strategies(account):
            for p in strat.legs:
                if p.kind != "stock" or p.status != "open" or p.symbol not in dividends:
                    continue
                d = dividends[p.symbol]
                cf = (1 if p.side == "buy" else -1) * p.quantity * d
                account.cash += cf
                p.realized_pnl += cf
                self.db.add(Trade(account_id=account.id, strategy_id=strat.id, leg_id=p.id, trade_date=day,
                                  action="DIVIDEND", kind="stock", symbol=p.symbol, quantity=p.quantity, price=d,
                                  multiplier=1, cash_flow=cf, realized_pnl=cf, price_source="dividend",
                                  data_quality="simulated" if account.kind == "simulation" else "settlement",
                                  note=f"{'received' if cf > 0 else 'paid (short stock)'} {d:.4f}/share"))
                events.append({"event": "dividend", "symbol": p.symbol, "amount": d, "shares": p.quantity,
                               "cash_flow": cf, "settlement": d})
        self.db.commit()
        return events

    def process_early_exercise(self, account: Account, ctx: MarketContext, day: date,
                               dividends_tomorrow: dict[str, float]) -> list[dict]:
        """Rational early exercise by option HOLDERS (counterparties for our short legs):
          * ITM calls are exercised on the last trading day before an ex-date when the dividend
            exceeds the call's remaining time value;
          * ITM American puts are exercised when their value has fallen to intrinsic value.
        Our own long legs are exercised under the same rules only if the execution setting
        'early_exercise_longs' is on."""
        if self.exec.get("early_assignment", "rational") == "off":
            return []
        from ..pricing.dividends import call_dividend_exercise, put_at_exercise_boundary
        longs_too = bool(self.exec.get("early_exercise_longs", False))
        events = []
        for strat in self.open_strategies(account):
            for p in sorted([x for x in strat.legs if x.kind == "option" and x.status == "open"
                             and x.expiration > day], key=lambda x: x.side != "sell"):
                if p.side == "buy" and not longs_too:
                    continue
                S = ctx.spot(p.symbol)[0]
                mid = ctx.option_quote(p.symbol, p.option_type, p.strike, p.expiration, p.entry_iv).mid
                reason = None
                if p.option_type == "call" and p.symbol in dividends_tomorrow and \
                        call_dividend_exercise(S, p.strike, mid, dividends_tomorrow[p.symbol]):
                    reason = (f"dividend {dividends_tomorrow[p.symbol]:.2f} tomorrow > time value "
                              f"{max(mid - (S - p.strike), 0):.2f}")
                elif p.option_type == "put" and put_at_exercise_boundary(S, p.strike, mid):
                    reason = f"put at early-exercise boundary (value {mid:.2f} = intrinsic {p.strike - S:.2f})"
                if reason:
                    events.append(self._exercise_leg(account, strat, p, S, day, "early_exercise", reason))
            self.db.flush()
            self._maybe_close_strategy(strat, day)
        self.db.commit()
        return events

    def process_expirations(self, account: Account, through: date, settle_price) -> list[dict]:
        """Settle every open option leg expiring on or before `through`.

        settle_price(symbol, expiration_date) -> underlying closing price on that date.
        OCC exercise-by-exception: options ITM by >= $0.01 are exercised/assigned;
        others expire worthless. ITM long options follow the account exercise policy.
        """
        events = []
        policy = self.exec.get("exercise_policy", "exercise")
        for strat in self.open_strategies(account):
            # Expiration falling on a market holiday is settled on the preceding trading day
            expiring = sorted([p for p in strat.legs if p.kind == "option" and p.status == "open"
                               and last_trading_day_on_or_before(p.expiration) <= through],
                              key=lambda p: (p.expiration, p.side != "sell"))
            for p in expiring:
                S = float(settle_price(p.symbol, p.expiration))
                intrinsic = max(S - p.strike, 0.0) if p.option_type == "call" else max(p.strike - S, 0.0)
                sign = 1 if p.side == "buy" else -1
                n = p.quantity
                shares = n * p.multiplier
                day = min(p.expiration, through)
                if intrinsic >= 0.01 and p.side == "buy" and policy == "close_at_intrinsic":
                    comm, fees = self.costs("option", n)
                    realized = (intrinsic - p.entry_price) * shares - comm - fees
                    account.cash += intrinsic * shares - comm - fees
                    p.realized_pnl += realized
                    p.quantity, p.status, p.closed_at = 0.0, "closed", day
                    self.db.add(Trade(account_id=account.id, strategy_id=strat.id, leg_id=p.id, trade_date=day,
                                      action="STC", kind="option", symbol=p.symbol, option_type=p.option_type,
                                      strike=p.strike, expiration=p.expiration, quantity=n, price=intrinsic,
                                      multiplier=p.multiplier, commission=comm, fees=fees,
                                      cash_flow=intrinsic * shares - comm - fees, realized_pnl=realized,
                                      price_source="intrinsic_at_expiry", data_quality="settlement",
                                      note=f"closed at intrinsic, settlement {S:.2f}"))
                    events.append({**_leg_desc(p, n), "event": "closed_at_intrinsic", "settlement": S})
                elif intrinsic >= 0.01:
                    events.append(self._exercise_leg(account, strat, p, S, day, "intrinsic_at_expiry"))
                else:
                    realized = -sign * p.entry_price * shares
                    p.realized_pnl += realized
                    p.quantity, p.status, p.closed_at = 0.0, "expired", day
                    self.db.add(Trade(account_id=account.id, strategy_id=strat.id, leg_id=p.id, trade_date=day,
                                      action="EXPIRE", kind="option", symbol=p.symbol, option_type=p.option_type,
                                      strike=p.strike, expiration=p.expiration, quantity=n, price=0.0,
                                      multiplier=p.multiplier, cash_flow=0.0, realized_pnl=realized,
                                      price_source="expired_worthless", data_quality="settlement",
                                      note=f"settlement {S:.2f}"))
                    events.append({**_leg_desc(p, n), "event": "expired", "settlement": S})
            self.db.flush()
            self._maybe_close_strategy(strat, through)
        self.db.commit()
        return events

    # ------------------------------------------------------ mark to market --
    def portfolio(self, account: Account, ctx: MarketContext | None = None) -> dict:
        ctx = ctx or self.context_for(account)
        today = self.today(account)
        strategies, warnings = [], []
        tot = {"market_value": 0.0, "unrealized": 0.0, "requirement": 0.0,
               "greeks": {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0, "rho": 0.0},
               "dollar_delta": 0.0}
        exposure_u, exposure_e, exposure_t = {}, {}, {"call": 0, "put": 0, "stock": 0}
        max_loss_total, unlimited_any = 0.0, False
        upcoming = []
        for s in self.open_strategies(account):
            legs_out = []
            try:
                S, s_quality = ctx.spot(s.underlying)
            except Exception as e:
                warnings.append(f"{s.underlying}: price unavailable ({e}); marks use entry prices")
                S, s_quality = None, "unavailable"
            q = ctx.dividend_yield(s.underlying) if S else 0.0
            strat_legs_now = []
            s_mv = s_unr = 0.0
            for p in s.legs:
                if p.status != "open":
                    continue
                leg = pos_to_leg(p)
                mark, iv, quality, src, flags = p.entry_price, p.entry_iv, "unavailable", "entry", []
                div_info = None
                if S is not None:
                    if p.kind == "stock":
                        mark, quality, src = S, s_quality, "spot"
                    else:
                        try:
                            px = ctx.option_quote(p.symbol, p.option_type, p.strike, p.expiration, p.entry_iv)
                            mark, iv, quality, src = px.mid, px.iv or p.entry_iv, px.quality, px.source
                        except Exception as e:
                            warnings.append(f"{p.symbol} {p.option_type} {p.strike}: quote failed ({e})")
                units = leg.units
                mv = units * mark
                unr = units * (mark - p.entry_price)
                g = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0, "rho": 0.0}
                if S is not None:
                    gl = Leg.from_dict(leg.to_dict())
                    gl.iv = iv or gl.iv
                    g = position_greeks([gl], S, today, ctx.r, q, ctx.model)
                dte = (p.expiration - today).days if p.expiration else None
                if p.kind == "option" and S is not None:
                    intrinsic = max(S - p.strike, 0) if p.option_type == "call" else max(p.strike - S, 0)
                    extrinsic = mark - intrinsic
                    if p.side == "sell" and intrinsic > 0:
                        flags.append("short_itm")
                        if extrinsic < 0.10:
                            flags.append("early_assignment_risk")
                        if p.option_type == "call":
                            nd = ctx.next_dividend(p.symbol, today, p.expiration)
                            if nd and nd[1] > extrinsic:
                                flags.append("dividend_assignment_risk")
                                div_info = {"ex_date": nd[0].isoformat(), "amount": nd[1], "status": nd[2],
                                            "extrinsic": extrinsic}
                        if dte is not None and dte <= 3:
                            flags.append("assignment_at_expiry_likely")
                    if dte is not None and dte <= 7:
                        upcoming.append({"strategy_id": s.id, "leg_id": p.id, "symbol": p.symbol,
                                         "option_type": p.option_type, "strike": p.strike,
                                         "expiration": p.expiration.isoformat(), "dte": dte, "side": p.side,
                                         "itm": intrinsic > 0})
                    exposure_t[p.option_type] += p.quantity * (1 if p.side == "buy" else -1)
                    exposure_e.setdefault(p.expiration.isoformat(), {"contracts": 0.0, "delta": 0.0,
                                                                     "theta": 0.0, "vega": 0.0})
                    ee = exposure_e[p.expiration.isoformat()]
                    ee["contracts"] += p.quantity * (1 if p.side == "buy" else -1)
                    for k in ("delta", "theta", "vega"):
                        ee[k] += g[k]
                else:
                    exposure_t["stock"] += units
                le = Leg.from_dict(leg.to_dict())
                le.entry_price = mark
                le.iv = iv or le.iv
                strat_legs_now.append(le)
                legs_out.append({"id": p.id, "kind": p.kind, "option_type": p.option_type, "side": p.side,
                                 "quantity": p.quantity, "strike": p.strike,
                                 "expiration": p.expiration.isoformat() if p.expiration else None,
                                 "multiplier": p.multiplier, "entry_price": p.entry_price, "entry_iv": p.entry_iv,
                                 "mark": mark, "iv": iv, "mark_quality": quality, "mark_source": src,
                                 "market_value": mv, "unrealized": unr, "realized": p.realized_pnl,
                                 "return_pct": (unr / abs(units * p.entry_price)) if p.entry_price else None,
                                 "dte": dte, "greeks": g, "flags": flags, "contract_symbol": p.contract_symbol,
                                 "dividend_risk": div_info,
                                 "opened_at": p.opened_at.isoformat()})
                s_mv += mv
                s_unr += unr
                for k in g:
                    tot["greeks"][k] += g[k]
                if S is not None:
                    tot["dollar_delta"] += g["delta"] * S
            req = self.requirement_for(account, self.strategy_legs(s), ctx)["requirement"] if S is not None else \
                s.entry_snapshot.get("requirement", 0.0)
            wc = (None, False, "n/a")
            if S is not None and strat_legs_now:
                wc = worst_case(strat_legs_now, S, today, ctx.r, q, ctx.model)
                if wc[1]:
                    unlimited_any = True
                elif wc[0] is not None:
                    max_loss_total += wc[0]
            realized_s = sum(p.realized_pnl for p in s.legs)
            u = exposure_u.setdefault(s.underlying, {"market_value": 0.0, "delta": 0.0, "dollar_delta": 0.0,
                                                     "strategies": 0, "price": S})
            u["market_value"] += s_mv
            u["strategies"] += 1
            u["delta"] += sum(l["greeks"]["delta"] for l in legs_out)
            u["dollar_delta"] += sum(l["greeks"]["delta"] for l in legs_out) * (S or 0)
            strategies.append({"id": s.id, "name": s.name, "template_id": s.template_id, "underlying": s.underlying,
                               "underlying_price": S, "underlying_quality": s_quality,
                               "opened_at": s.opened_at.isoformat(), "legs": legs_out, "market_value": s_mv,
                               "unrealized": s_unr, "realized": realized_s, "requirement": req,
                               "worst_case_from_now": wc[0], "unlimited_loss": wc[1], "worst_case_method": wc[2],
                               "entry": s.entry_snapshot,
                               "greeks": {k: sum(l["greeks"][k] for l in legs_out) for k in tot["greeks"]}})
            tot["market_value"] += s_mv
            tot["unrealized"] += s_unr
            tot["requirement"] += req
        realized_total = float(sum(t.realized_pnl for t in self.db.scalars(
            select(Trade).where(Trade.account_id == account.id))))
        margin = {"mode": account.settings.get("margin_mode", "reg_t_strategy"), "total": tot["requirement"],
                  "by_underlying": {}}
        try:
            margin = self.account_requirement(account, ctx)
            tot["requirement"] = margin["total"]
        except Exception as e:  # quotes unavailable: fall back to the strategy-level sum
            warnings.append(f"account-level margin unavailable ({e}); strategy-level Reg-T shown")
        equity = account.cash + tot["market_value"]
        return {
            "account": {"id": account.id, "name": account.name, "kind": account.kind,
                        "starting_capital": account.starting_capital, "cash": account.cash,
                        "cash_reserved": tot["requirement"], "buying_power": account.cash - tot["requirement"],
                        "positions_value": tot["market_value"], "equity": equity,
                        "realized_pnl": realized_total, "unrealized_pnl": tot["unrealized"],
                        "total_pnl": equity - account.starting_capital,
                        "total_return": equity / account.starting_capital - 1,
                        "margin_utilization": (tot["requirement"] / equity) if equity > 0 else None,
                        "max_potential_loss": None if unlimited_any else max_loss_total,
                        "max_potential_loss_unlimited": unlimited_any,
                        "valuation_date": today.isoformat(), "context": ctx.kind, "settings": account.settings,
                        "identity_check": abs(equity - (account.starting_capital + realized_total + tot["unrealized"]))},
            "greeks": tot["greeks"], "dollar_delta": tot["dollar_delta"], "margin": margin,
            "risk_limits": self._limits_status(account, ctx, warnings),
            "strategies": strategies,
            "exposure": {"by_underlying": exposure_u, "by_expiration": exposure_e, "by_type": exposure_t},
            "upcoming_expirations": sorted(upcoming, key=lambda x: x["dte"]),
            "warnings": warnings,
        }
