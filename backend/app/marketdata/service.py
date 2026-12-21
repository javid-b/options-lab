"""Market data service: provider selection, fallback, caching, rate limiting
and chain enrichment (our own IV and Greeks alongside provider values).

Fallback policy
---------------
Requests go to the primary provider, then to each configured fallback that
supports the capability. The SIMULATED provider is never used as an automatic
fallback for a real symbol (that would fabricate data); it is only used when
explicitly selected. If every provider fails, an expired cache entry is
served with ``stale=True`` and a warning.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timezone

import numpy as np

from ..pricing import engine
from ..pricing.iv_vector import implied_vol_vector
from .base import DataQuality, NotSupported, ProviderError, SymbolNotFound, now_utc, to_dict
from .cache import Cache
from .dividends import project_dividends
from .providers.alphavantage import AlphaVantageProvider
from .providers.fmp import FMPProvider
from .providers.massive import MassiveProvider
from .providers.simulated import SimulatedProvider
from .providers.tradier import TradierProvider
from .providers.yahoo import YahooProvider
from .ratelimit import RateLimiter

TTL = {"search": 7 * 86400, "quote": 30, "history": 6 * 3600, "expirations": 3600, "chain": 60,
       "dividend": 86400, "dividends": 86400}

PROVIDER_CLASSES = {"yahoo": YahooProvider, "tradier": TradierProvider, "massive": MassiveProvider,
                    "alphavantage": AlphaVantageProvider, "fmp": FMPProvider, "simulated": SimulatedProvider}


class MarketDataService:
    def __init__(self, config: dict, secrets, cache: Cache, instruments=None, rates=None,
                 provider_factory=None, today=date.today):
        self.config = config
        self.secrets = secrets
        self.cache = cache
        self.today = today
        self._instruments = instruments
        self._rates = rates or (lambda: (0.04, 0.0))
        self.providers = {}
        self.limiters = {}
        self.provider_errors = {}
        factory = provider_factory or self._make_provider
        for pid in PROVIDER_CLASSES:
            try:
                p = factory(pid)
                if p is None:
                    continue
                self.providers[pid] = p
                self.limiters[pid] = RateLimiter(p.calls_per_minute, getattr(p, "per_day", None))
            except Exception as e:  # provider unusable (e.g. library missing)
                self.provider_errors[pid] = str(e)

    def _make_provider(self, pid):
        pc = (self.config.get("providers") or {}).get(pid, {})
        key = self.secrets.get(pid) if self.secrets else None
        if pid == "yahoo":
            return YahooProvider()
        if pid == "tradier":
            return TradierProvider(key, environment=pc.get("environment", "sandbox"))
        if pid == "massive":
            return MassiveProvider(key, plan=pc.get("plan", "basic"),
                                   base_url=pc.get("base_url", "https://api.polygon.io"))
        if pid == "alphavantage":
            return AlphaVantageProvider(key, premium=bool(pc.get("premium", False)))
        if pid == "fmp":
            return FMPProvider(key)
        if pid == "simulated":
            return SimulatedProvider(instruments=self._instruments, rates=self._rates, today=self.today)
        return None

    # ------------------------------------------------------------ routing --
    @property
    def primary(self) -> str:
        return self.config.get("primary", "yahoo")

    def chain_order(self, cap: str) -> list[str]:
        primary = self.primary
        if primary == "simulated":
            return ["simulated"]
        order = [primary] + [p for p in self.config.get("fallbacks", []) if p != primary and p != "simulated"]
        out = []
        for pid in order:
            p = self.providers.get(pid)
            if not p or not p.supports(cap):
                continue
            if p.requires_key and not getattr(p, "api_key", None):
                continue
            out.append(pid)
        return out

    def _call(self, cap: str, method: str, args: tuple, ttl: float):
        key = f"{self.primary}|{method}|" + "|".join(str(a) for a in args)
        hit = self.cache.get(key)
        if hit:
            v = hit["value"]
            v["cached"] = True
            return v
        warnings = []
        order = self.chain_order(cap)
        if not order:
            raise ProviderError(f"No configured provider supports {cap}. Configure one in Settings.")
        not_found = None
        for pid in order:
            p = self.providers[pid]
            try:
                self.limiters[pid].acquire()
                data = getattr(p, method)(*args)
                env = {"data": to_dict(data), "provider": pid, "provider_name": p.name,
                       "quality": p.quality.value, "as_of": now_utc(), "cached": False, "stale": False,
                       "warnings": warnings}
                if env["data"] not in ([], {}, None):  # an empty answer is not worth keeping
                    self.cache.set(key, env, ttl)
                return env
            except SymbolNotFound as e:
                not_found = e
                warnings.append(f"{p.name}: {e}")
            except (ProviderError, NotSupported) as e:
                warnings.append(f"{p.name}: {e}")
            except Exception as e:  # unexpected provider failure must not crash the app
                warnings.append(f"{p.name}: unexpected error {type(e).__name__}: {e}")
        stale = self.cache.get(key, allow_stale=True)
        if stale:
            v = stale["value"]
            v.update({"cached": True, "stale": True,
                      "warnings": warnings + ["All providers failed; showing STALE cached data from "
                                              + datetime.fromtimestamp(stale["created"], timezone.utc)
                                              .isoformat(timespec="seconds")]})
            return v
        if not_found and len(warnings) == 1:
            raise not_found
        raise ProviderError("; ".join(warnings) or "no provider available")

    # -------------------------------------------------------------- public --
    def search(self, query: str):
        return self._call("search", "search", (query.strip(),), TTL["search"])

    def quote(self, symbol: str):
        return self._call("quote", "quote", (symbol.upper(),), TTL["quote"])

    def history(self, symbol: str, start: date, end: date):
        return self._call("history", "history", (symbol.upper(), start, end), TTL["history"])

    # ------------------------------------------------------ options source --
    @property
    def options_source(self) -> str:
        """'modelled' only applies to real instruments; the simulated provider already models its own chains."""
        src = self.config.get("options_source", "provider")
        return "modelled" if src == "modelled" and self.primary != "simulated" else "provider"

    def _modelled(self):
        from .modelled import ModelledOptions
        return ModelledOptions(self, spread_pct=float(self.config.get("modelled_spread_pct", 0.03)))

    def expirations(self, symbol: str):
        if self.options_source == "modelled":
            return self._modelled().expirations(symbol)
        env = self._call("expirations", "expirations", (symbol.upper(),), TTL["expirations"])
        today = self.today()
        env["data"] = [e for e in env["data"] if date.fromisoformat(e) >= today]
        if not env["data"]:
            raise ProviderError(f"{env['provider_name']} returned no current option expirations for {symbol.upper()}.")
        return env

    def dividend_yield(self, symbol: str) -> tuple[float, str]:
        ov = (self.config.get("dividend_overrides") or {}).get(symbol.upper())
        if ov is not None:
            return float(ov), "user override"
        try:
            env = self._call("dividends", "dividend_yield", (symbol.upper(),), TTL["dividend"])
            if env["data"] is not None:
                return float(env["data"]), env["provider_name"]
        except ProviderError:
            pass
        return 0.0, "unknown - assumed 0% (set an override in Settings)"

    def dividend_schedule(self, symbol: str, horizon_days: int = 730) -> dict:
        """History + projected ex-dividend dates. Never raises: unknown -> empty schedule."""
        try:
            env = self._call("dividends", "dividends", (symbol.upper(),), TTL["dividends"])
            hist, src, quality = env["data"], env["provider_name"], env["quality"]
        except ProviderError as e:
            return {"symbol": symbol.upper(), "history": [], "projected": [], "frequency": None,
                    "source": f"unavailable ({e})"}
        proj = project_dividends(hist, self.today(), horizon_days)
        return {"symbol": symbol.upper(), "history": hist[-12:], **proj, "source": src, "quality": quality}

    def chain(self, symbol: str, expiration: str, model: str = "baw"):
        if self.options_source == "modelled":
            env = self._modelled().chain(symbol, expiration)
        else:
            env = self._call("chain", "chain", (symbol.upper(), expiration), TTL["chain"])
        q = self.quote(symbol)
        spot = q["data"]["price"]
        r, _ = self._rates()
        div, div_src = self.dividend_yield(symbol)
        rows = enrich_chain(env["data"], spot, self.today(), r, div, model)
        out = dict(env)
        out["data"] = rows
        out["underlying"] = {"symbol": symbol.upper(), "price": spot, "quality": q["quality"],
                             "as_of": q["as_of"], "dividend_yield": div, "dividend_source": div_src,
                             "risk_free_rate": r}
        return out

    def status(self):
        rows = []
        for pid, cls in PROVIDER_CLASSES.items():
            p = self.providers.get(pid)
            d = p.describe() if p else {"id": pid, "name": cls.name, "error": self.provider_errors.get(pid)}
            if p:
                d["rate_limit"] = self.limiters[pid].status()
                d["key"] = self.secrets.describe(pid) if (self.secrets and p.requires_key) else None
                d["active"] = pid in self.chain_order("quote") or pid == self.primary
            rows.append(d)
        return {"primary": self.primary, "fallbacks": self.config.get("fallbacks", []), "providers": rows,
                "options_source": self.options_source,
                "cache": self.cache.stats(),
                "key_storage": self.secrets.backend if self.secrets else None}


def enrich_chain(rows: list[dict], spot: float, today: date, r: float, q: float, model: str = "baw") -> list[dict]:
    """Add mid, spread, liquidity flags, moneyness, model IV (from mid) and model Greeks."""
    if not rows:
        return []
    n = len(rows)
    K = np.array([r_["strike"] for r_ in rows], float)
    is_call = np.array([r_["option_type"] == "call" for r_ in rows])
    T = np.array([max((date.fromisoformat(r_["expiration"]) - today).days, 0) / 365.0 for r_ in rows])
    # 0DTE: treat as a quarter of a day remaining so IV/Greeks stay defined intraday
    T = np.where(T <= 0, 0.25 / 365.0, T)
    bid = np.array([np.nan if r_.get("bid") is None else r_["bid"] for r_ in rows], float)
    ask = np.array([np.nan if r_.get("ask") is None else r_["ask"] for r_ in rows], float)
    valid_q = (bid > 0) & (ask > 0) & (ask >= bid)
    mid = np.where(valid_q, (bid + ask) / 2, np.nan)
    iv_model = implied_vol_vector(mid, spot, K, T, r, q, is_call, model)
    prov_iv = np.array([np.nan if r_.get("provider_iv") in (None, 0) else r_["provider_iv"] for r_ in rows], float)
    iv_use = np.where(np.isfinite(iv_model), iv_model, prov_iv)
    iv_src = np.where(np.isfinite(iv_model), "model_from_mid", np.where(np.isfinite(prov_iv), "provider", "none"))
    sig = np.where(np.isfinite(iv_use), iv_use, 0.3)
    g = engine.greeks(model, spot, K, T, r, q, sig, is_call)
    theo = engine.price(model, spot, K, T, r, q, sig, is_call)
    strikes = np.unique(K)
    atm_k = strikes[np.argmin(np.abs(strikes - spot))] if len(strikes) else None
    out = []
    for i, row in enumerate(rows):
        d = dict(row)
        m = None if not np.isfinite(mid[i]) else float(mid[i])
        spread = None if not valid_q[i] else float(ask[i] - bid[i])
        d["mid"] = m
        d["spread"] = spread
        d["spread_pct"] = (spread / m) if (spread is not None and m) else None
        if K[i] == atm_k:
            d["moneyness"] = "ATM"
        elif (is_call[i] and K[i] < spot) or (not is_call[i] and K[i] > spot):
            d["moneyness"] = "ITM"
        else:
            d["moneyness"] = "OTM"
        flags = []
        if not valid_q[i]:
            flags.append("no_two_sided_quote")
        elif d["spread_pct"] is not None and d["spread_pct"] > 0.10 and spread > 0.05:
            flags.append("wide_spread")
        if row.get("open_interest") is not None and row["open_interest"] < 100:
            flags.append("low_open_interest")
        if row.get("volume") is not None and (row["volume"] or 0) == 0:
            flags.append("no_volume_today")
        d["liquidity_flags"] = flags
        has_iv = bool(np.isfinite(iv_use[i]))
        d["iv"] = float(iv_use[i]) if has_iv else None
        d["iv_source"] = str(iv_src[i])
        d["greeks"] = {k: (float(g[k][i]) if has_iv else None) for k in ("delta", "gamma", "theta", "vega", "rho")}
        d["theoretical"] = float(theo[i]) if has_iv else None
        d["dte"] = int(round(T[i] * 365)) if T[i] > 0.01 else 0
        out.append(d)
    out.sort(key=lambda x: (x["strike"], x["option_type"]))
    return out
