"""MODELLED option chains, built from real underlying data.

Used where no option quotes can be obtained (e.g. a cloud server that Yahoo refuses option data to). It is a
model, not a market:

* underlying price, price history, dividends: the real data provider (Yahoo etc.);
* expiration dates: the standard US listing schedule (weekly Fridays, monthly third Fridays, January LEAPS;
  daily for SPY/QQQ/IWM), moved to the prior trading day for exchange holidays. Whether a given symbol
  actually has listed options, and which expirations it has, is NOT known;
* at-the-money implied volatility: the matching Cboe volatility index (^VIX for S&P 500 ETFs, ^VXN for QQQ,
  ^RVX for IWM, ^VXD for DIA) when available, otherwise realised volatility x a volatility risk premium;
* term structure: sigma(T) = sigma_LR + (sigma_30d - sigma_LR) * min(sqrt(30 / days), 2.5);
* skew/smile: sigma(K) = sigma_ATM(T) * (1 - s*k + 0.25*s*k^2), k = ln(K/F) / sqrt(T);
* price: Barone-Adesi-Whaley American; bid/ask = model mid -/+ a modelled half-spread;
* volume and open interest: not available -> null (never invented).

Every response carries quality "modelled" and the parameters used, so it is never mistaken for quotes.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np

from ..pricing import baw_price
from ..simulation.calendar import is_trading_day, last_trading_day_on_or_before, trading_days_after
from ..strategy.templates import standard_strike_step
from .base import DataQuality, ProviderError
from .providers.simulated import third_friday

DAILY_EXPIRY = {"SPY", "QQQ", "IWM"}
VOL_INDEX = {"SPY": "^VIX", "VOO": "^VIX", "IVV": "^VIX", "SPLG": "^VIX", "QQQ": "^VXN", "IWM": "^RVX",
             "DIA": "^VXD"}
INDEX_LIKE = {"SPY", "VOO", "IVV", "SPLG", "QQQ", "IWM", "DIA", "VTI", "MDY", "RSP"}
VRP = 1.10            # implied vol is on average above realised vol (volatility risk premium)
SKEW_INDEX, SKEW_SINGLE = 0.15, 0.08
TERM_CAP = 2.5
MIN_IV, MAX_IV = 0.05, 2.5

NOTE = ("MODELLED prices, not market quotes: computed from the live underlying price with a model volatility "
        "surface. Expirations follow the standard listing schedule and may not all be listed for this symbol. "
        "Volume and open interest are not available.")


def schedule(symbol: str, today: date, weeklies: int = 8, months: int = 12, daily_days: int = 10) -> list[date]:
    """Standard US equity-option expiration schedule, holiday-adjusted to the prior trading day."""
    raw = set()
    first_fri = today + timedelta(days=(4 - today.weekday()) % 7)
    for i in range(weeklies):
        raw.add(first_fri + timedelta(weeks=i))
    for i in range(months + 1):
        mm = (today.month - 1 + i) % 12 + 1
        yy = today.year + (today.month - 1 + i) // 12
        raw.add(third_friday(yy, mm))
    raw.add(third_friday(today.year + 1, 1))
    raw.add(third_friday(today.year + 2, 1))
    if symbol.upper() in DAILY_EXPIRY:
        raw.update(trading_days_after(today, daily_days))
    out = set()
    for d in raw:
        d = d if is_trading_day(d) else last_trading_day_on_or_before(d)
        if d > today:   # an option expiring today cannot be opened sensibly after the close; keep future dates
            out.add(d)
    return sorted(out)


SPLIT_RATIOS = [n for n in (2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 40, 50)] + [1.5, 4 / 3, 1.25]


def split_like(ratio: float, tol: float = 0.03) -> bool:
    """Close-to-close ratio that matches a common split or reverse split (history is unadjusted)."""
    for n in SPLIT_RATIOS:
        if abs(ratio * n - 1) < tol or abs(ratio / n - 1) < tol:
            return True
    return False


def realised_vol(closes: list[float], window: int) -> float | None:
    """Annualised close-to-close volatility over the last `window` returns. Returns that look like a stock
    split or reverse split (e.g. x0.25, x0.5, x10) are removed, because the price history is not
    split-adjusted and a split is not a price move."""
    c = np.asarray([x for x in closes if x and x > 0], dtype=float)
    if len(c) < window + 1:
        return None
    seg = c[-(window + 1):]
    ratios = seg[1:] / seg[:-1]
    keep = np.array([not split_like(x) for x in ratios])
    r = np.log(ratios[keep])
    if len(r) < max(5, window // 2):
        return None
    return float(np.std(r, ddof=1) * math.sqrt(252))


def atm_vol(params: dict, days: float) -> float:
    s30, slr = params["sigma_30d"], params["sigma_long"]
    w = min(math.sqrt(30.0 / max(days, 1.0)), TERM_CAP)
    return float(min(max(slr + (s30 - slr) * w, MIN_IV), MAX_IV))


def smile_vol(atm: float, skew: float, S: float, K, T: float, r: float, q: float):
    F = S * math.exp((r - q) * T)
    k = np.log(np.asarray(K, dtype=float) / F) / math.sqrt(max(T, 1 / 365))
    return np.clip(atm * (1 - skew * k + 0.25 * skew * k * k), MIN_IV, MAX_IV)


def strike_grid(S: float, sigma: float, T: float, max_strikes: int = 120) -> np.ndarray:
    step = standard_strike_step(S)
    width = min(max(0.20, 4.0 * sigma * math.sqrt(T)), 0.80)
    lo, hi = S * (1 - width), S * (1 + width)
    n = (hi - lo) / step
    if n > max_strikes:
        step *= math.ceil(n / max_strikes)
    lo_k = max(step, math.ceil(lo / step) * step)
    return np.round(np.arange(lo_k, hi + step / 2, step), 4)


def half_spread(mid: np.ndarray, spread_pct: float) -> np.ndarray:
    """Modelled half-spread: proportional part plus a 1-cent floor component."""
    return np.maximum(0.01, 0.5 * spread_pct * mid + 0.01)


class ModelledOptions:
    """Builds expirations and chains on top of a MarketDataService's real underlying data."""

    def __init__(self, svc, spread_pct: float = 0.03):
        self.svc = svc
        self.spread_pct = spread_pct

    # ------------------------------------------------------------ inputs --
    def params(self, symbol: str) -> dict:
        sym = symbol.upper()
        key = f"modelled|params|{sym}|{self.svc.today().isoformat()}"
        hit = self.svc.cache.get(key) if self.svc.cache else None
        if hit:
            return hit["value"]
        today = self.svc.today()
        hist = self.svc.history(sym, today - timedelta(days=400), today)
        closes = [b["close"] for b in hist["data"]]
        rv20, rv60, rv252 = (realised_vol(closes, w) for w in (20, 60, 252))
        if rv20 is None:
            raise ProviderError(f"Not enough price history for {sym} to model option prices "
                                f"({len(closes)} daily closes).")
        rv60 = rv60 or rv20
        rv252 = rv252 or rv60
        sigma_long = min(max(rv252 * VRP, MIN_IV), MAX_IV)
        s30, src = None, None
        vix = VOL_INDEX.get(sym)
        if vix:
            try:
                v = self.svc.quote(vix)["data"]["price"]
                if v and 3 < v < 150:
                    s30, src = v / 100.0, f"{vix} (Cboe volatility index)"
            except ProviderError:
                pass
        if s30 is None:
            s30 = (0.6 * rv20 + 0.4 * rv60) * VRP
            src = f"realised vol (0.6 x 20d {rv20:.1%} + 0.4 x 60d {rv60:.1%}) x {VRP:.2f}"
        s30 = min(max(s30, MIN_IV), MAX_IV)
        out = {"sigma_30d": s30, "sigma_long": sigma_long, "sigma_30d_source": src,
               "rv20": rv20, "rv60": rv60, "rv252": rv252, "vrp": VRP,
               "skew": SKEW_INDEX if sym in INDEX_LIKE else SKEW_SINGLE,
               "history_provider": hist["provider_name"], "n_closes": len(closes)}
        if self.svc.cache:
            self.svc.cache.set(key, out, 6 * 3600)
        return out

    def _quote(self, symbol: str):
        q = self.svc.quote(symbol)
        if not q["data"].get("price"):
            raise ProviderError(f"No price for {symbol.upper()}; cannot model options.")
        return q

    # ------------------------------------------------------------ outputs --
    def expirations(self, symbol: str) -> dict:
        q = self._quote(symbol)
        exps = [d.isoformat() for d in schedule(symbol, self.svc.today())]
        return self._env(exps, q, [NOTE])

    def chain(self, symbol: str, expiration: str) -> dict:
        sym = symbol.upper()
        q = self._quote(sym)
        S = float(q["data"]["price"])
        exp = date.fromisoformat(expiration)
        today = self.svc.today()
        days = (exp - today).days
        if days <= 0:
            return self._env([], q, [NOTE])
        T = days / 365.0
        r, _ = self.svc._rates()
        div, _src = self.svc.dividend_yield(sym)
        p = self.params(sym)
        atm = atm_vol(p, days)
        strikes = strike_grid(S, atm, T)
        rows = []
        ymd = exp.strftime("%y%m%d")
        for typ in ("call", "put"):
            ivs = smile_vol(atm, p["skew"], S, strikes, T, r, div)
            mids = np.asarray(baw_price(S, strikes, T, r, div, ivs, typ == "call"), dtype=float)
            hs = half_spread(mids, self.spread_pct)
            for K, iv, mid, h in zip(strikes, ivs, mids, hs):
                bid = max(0.0, math.floor((mid - h) * 100) / 100)
                ask = math.ceil((mid + h) * 100) / 100
                occ = f"{sym}{ymd}{'C' if typ == 'call' else 'P'}{int(round(K * 1000)):08d}"
                rows.append({"contract_symbol": occ, "underlying": sym, "option_type": typ, "strike": float(K),
                             "expiration": expiration, "bid": bid, "ask": ask, "last": None, "volume": None,
                             "open_interest": None, "multiplier": 100.0, "provider_iv": float(iv),
                             "extra": {"model_mid": float(mid), "modelled": True}})
        env = self._env(rows, q, [NOTE])
        env["model"] = {**p, "atm_iv": atm, "days": days, "spread_pct": self.spread_pct,
                        "dividend_yield": div, "risk_free_rate": r}
        return env

    def _env(self, data, q, warnings):
        return {"data": data, "provider": "modelled",
                "provider_name": f"Modelled from {q['provider_name']} prices", "quality": DataQuality.MODELLED.value,
                "as_of": q["as_of"], "cached": False, "stale": bool(q.get("stale")), "warnings": list(warnings)}
