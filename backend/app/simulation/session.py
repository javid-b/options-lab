"""Fast-forward simulation sessions.

A session owns a SIMULATION account (a sandbox, so the paper account is never
altered by a hypothetical future). Its market follows one reproducible path
(seed, path_index) day by day. At every step all positions are repriced with
the pricing engine at the path's spot and implied-vol level, expirations are
settled (exercise / assignment / worthless) and a snapshot is stored.
Trading inside the session uses the normal account engine with a
SimulationContext.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from ..db import Account, PositionLeg, SimulationSession, Strategy
from ..portfolio.account import AccountService
from ..portfolio.context import SimulationContext
from .paths import single_path


def path_state(sess: SimulationSession, day_index: int | None = None) -> dict:
    d = sess.day_index if day_index is None else day_index
    p = sess.path
    divs = {a["symbol"]: a.get("div", 0.0) for a in sess.config["assets"]}
    upcoming = {s: [e for e in (p.get("dividends") or {}).get(s, []) if e["day"] > d] for s in p["spot"]}
    return {s: {"spot": p["spot"][s][d], "iv_shift": p["iv"][s][d] - p["iv0"][s], "base_iv": p["iv0"][s],
                "iv_level": p["iv"][s][d], "div": divs.get(s, 0.0), "dividends": upcoming[s]} for s in p["spot"]}


def session_context(sess: SimulationSession, settings: dict) -> SimulationContext:
    p = sess.path
    today = date.fromisoformat(p["dates"][sess.day_index])
    return SimulationContext(path_state(sess), today, sess.config["rate"], sess.config.get("pricing_model", "baw"),
                             settings["execution"])


class SessionManager:
    def __init__(self, db, settings: dict, make_account_service):
        self.db = db
        self.settings = settings
        self.make_svc = make_account_service  # Callable[[], AccountService]

    def _snapshot(self, sess: SimulationSession, svc: AccountService, account: Account) -> dict:
        pf = svc.portfolio(account, session_context(sess, self.settings))
        st = path_state(sess)
        a = pf["account"]
        return {"day": sess.day_index, "date": sess.path["dates"][sess.day_index],
                "spot": {s: v["spot"] for s, v in st.items()}, "iv": {s: v["iv_level"] for s, v in st.items()},
                "equity": a["equity"], "cash": a["cash"], "buying_power": a["buying_power"],
                "reserved": a["cash_reserved"], "realized": a["realized_pnl"], "unrealized": a["unrealized_pnl"],
                "positions_value": a["positions_value"], "greeks": pf["greeks"],
                "strategies": [{"id": s["id"], "name": s["name"], "market_value": s["market_value"],
                                "unrealized": s["unrealized"], "realized": s["realized"]} for s in pf["strategies"]]}

    def create(self, name: str, config: dict, seed: int, path_index: int, start: date,
               source_account: Account | None = None, source_portfolio: dict | None = None,
               starting_capital: float | None = None) -> SimulationSession:
        cfg = dict(config)
        cfg["seed"] = seed
        path = single_path(cfg, path_index, start)
        svc = self.make_svc()
        if source_account is not None:
            pf = source_portfolio
            sim_acct = svc.create_account(f"[SIM] {name}", pf["account"]["equity"], kind="simulation",
                                          acct_settings=dict(source_account.settings), clock=start,
                                          parent_id=source_account.id)
            sim_acct.cash = pf["account"]["cash"]
            marks = {l["id"]: l for s in pf["strategies"] for l in s["legs"]}
            for s in svc.open_strategies(source_account):
                ns = Strategy(account_id=sim_acct.id, name=s.name, template_id=s.template_id, underlying=s.underlying,
                              opened_at=start, entry_snapshot={**(s.entry_snapshot or {}),
                                                               "note": "re-based at marks when session started"})
                self.db.add(ns)
                for p in s.legs:
                    if p.status != "open":
                        continue
                    m = marks.get(p.id, {})
                    ns.legs.append(PositionLeg(kind=p.kind, option_type=p.option_type, side=p.side, quantity=p.quantity,
                                               quantity_initial=p.quantity, strike=p.strike, expiration=p.expiration,
                                               multiplier=p.multiplier, entry_price=m.get("mark", p.entry_price),
                                               entry_iv=m.get("iv") or p.entry_iv, symbol=p.symbol,
                                               contract_symbol=p.contract_symbol, opened_at=start))
            self.db.commit()
        else:
            sim_acct = svc.create_account(f"[SIM] {name}", starting_capital or 100000.0, kind="simulation",
                                          clock=start)
        sess = SimulationSession(name=name, account_id=sim_acct.id,
                                 source_account_id=source_account.id if source_account else None,
                                 config=cfg, seed=seed, path_index=path_index, day_index=0, path=path, history=[])
        self.db.add(sess)
        self.db.commit()
        snap = self._snapshot(sess, svc, sim_acct)
        sess.history = [snap]
        self.db.commit()
        return sess

    def account(self, sess) -> Account:
        return self.db.get(Account, sess.account_id)

    def _settle_fn(self, sess):
        dates = [date.fromisoformat(d) for d in sess.path["dates"]]

        def settle(symbol, exp: date):
            k = max([i for i, d in enumerate(dates) if d <= exp] or [0])
            return sess.path["spot"][symbol][k]
        return settle

    def step(self, sess: SimulationSession, n: int = 1) -> dict:
        svc = self.make_svc()
        acct = self.account(sess)
        last = len(sess.path["dates"]) - 1
        events = []
        new = []
        hist = list(sess.history or [])
        for _ in range(int(n)):
            if sess.day_index >= last:
                break
            sess.day_index += 1
            d = date.fromisoformat(sess.path["dates"][sess.day_index])
            acct.clock_date = d
            svc.context_for = lambda a, s=sess: session_context(s, self.settings)
            divs = sess.path.get("dividends") or {}
            today_div = {sym: e["amount"] for sym, evs in divs.items() for e in evs if e["day"] == sess.day_index}
            tomorrow_div = {sym: e["amount"] for sym, evs in divs.items() for e in evs if e["day"] == sess.day_index + 1}
            ev = svc.pay_dividends(acct, d, today_div)
            ev += svc.process_early_exercise(acct, session_context(sess, self.settings), d, tomorrow_div)
            ev += svc.process_expirations(acct, d, self._settle_fn(sess))
            for e in ev:
                e["date"] = d.isoformat()
            events.extend(ev)
            snap = self._snapshot(sess, svc, acct)
            snap["events"] = ev
            hist.append(snap)
            new.append(snap)
        sess.history = hist
        self.db.commit()
        return {"steps": new, "events": events, "day_index": sess.day_index, "at_end": sess.day_index >= last}

    def next_expiration_index(self, sess) -> int | None:
        acct = self.account(sess)
        today = date.fromisoformat(sess.path["dates"][sess.day_index])
        exps = sorted({p.expiration for s in self.db.scalars(select(Strategy).where(
            Strategy.account_id == acct.id, Strategy.status == "open")) for p in s.legs
            if p.kind == "option" and p.status == "open" and p.expiration > today})
        if not exps:
            return None
        dates = [date.fromisoformat(x) for x in sess.path["dates"]]
        for i, d in enumerate(dates):
            if d >= exps[0] or (i + 1 < len(dates) and dates[i + 1] > exps[0]):
                return i
        return len(dates) - 1

    def extend(self, sess: SimulationSession, extra_days: int):
        """Extend the horizon; earlier days are unchanged (per-day RNG blocks)."""
        cfg = dict(sess.config)
        cfg["days"] = int(cfg["days"]) + int(extra_days)
        start = date.fromisoformat(sess.path["dates"][0])
        sess.path = single_path(cfg, sess.path_index, start)
        sess.config = cfg
        self.db.commit()
