"""Paths and default settings."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent          # backend/
PROJECT_DIR = BASE_DIR.parent
DATA_DIR = Path(os.environ.get("OPTIONS_LAB_DATA", PROJECT_DIR / "data"))
DB_URL = os.environ.get("OPTIONS_LAB_DB_URL") or os.environ.get("DATABASE_URL") or \
    f"sqlite:///{DATA_DIR / 'options_lab.db'}"


def _csv_env(name: str) -> list[str]:
    return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]


def _int_env(name: str) -> int | None:
    v = os.environ.get(name, "").strip()
    return int(v) if v else None


# --- Hosted (server) deployment settings; all optional, unset = local desktop behaviour ---
# Shared secret required on every /api request except /api/health and /api/meta.
# Send it as "Authorization: Bearer <token>" (or "X-API-Key: <token>").
API_TOKEN = os.environ.get("OPTIONS_LAB_API_TOKEN", "").strip() or None
# Browser origins allowed to call the API cross-origin (e.g. a web/Expo/Capacitor build of the mobile app).
# Native mobile apps do not need CORS. "*" allows any origin (the token is still required).
CORS_ORIGINS = _csv_env("OPTIONS_LAB_CORS_ORIGINS")
# Compute caps for small instances: requests above these are rejected with a clear message, never silently reduced.
MAX_MC_PATHS = _int_env("OPTIONS_LAB_MAX_PATHS")
MAX_BACKTEST_YEARS = _int_env("OPTIONS_LAB_MAX_BACKTEST_YEARS")
MAX_OPTIMIZE_COMBOS = _int_env("OPTIONS_LAB_MAX_OPT_COMBOS")
# On a server, provider API keys come from environment variables only (the container disk is ephemeral).
KEYS_FROM_ENV_ONLY = os.environ.get("OPTIONS_LAB_KEYS_FROM_ENV_ONLY", "").lower() in ("1", "true", "yes")
# Set to 0 to hide /docs and /openapi.json.
SHOW_API_DOCS = os.environ.get("OPTIONS_LAB_API_DOCS", "1").lower() not in ("0", "false", "no")
# Serve the desktop web UI from the backend (if frontend/dist exists). Set 0 for an API-only server.
SERVE_FRONTEND = os.environ.get("OPTIONS_LAB_SERVE_FRONTEND", "1").lower() not in ("0", "false", "no")
API_VERSION = "1.0"
CACHE_PATH = DATA_DIR / "market_cache.db"
SECRETS_FALLBACK = DATA_DIR / "secrets.json"
FRONTEND_DIST = PROJECT_DIR / "frontend" / "dist"
MOBILE_DIST = PROJECT_DIR / "mobile" / "dist"

DEFAULT_SETTINGS = {
    "market_data": {
        "primary": "yahoo",
        "fallbacks": ["tradier", "massive", "fmp", "alphavantage"],
        "providers": {
            "tradier": {"environment": "sandbox"},
            "massive": {"plan": "basic", "base_url": "https://api.polygon.io"},
            "alphavantage": {"premium": False},
        },
        "dividend_overrides": {},
        # Where option chains come from:
        #   "provider" - download quotes from the data provider (Yahoo works from home networks), or
        #   "modelled" - compute them from the live underlying price (for cloud servers Yahoo refuses option data to).
        "options_source": os.environ.get("OPTIONS_LAB_OPTIONS_SOURCE", "provider"),
        "modelled_spread_pct": 0.03,   # modelled bid/ask: half-spread = 1.5% of mid + $0.01 (min $0.01)
    },
    "synthetic_instruments": {
        "DEMO": {"name": "Demo synthetic ETF (simulated)", "spot": 100.0, "iv": 0.22, "skew": 0.12,
                 "div_yield": 0.0},
    },
    "pricing": {
        # User assumption: set to the current 3-month US Treasury bill yield.
        "risk_free_rate": 0.04,
        "model": "baw",
    },
    "execution": {
        "fill_model": "natural",          # natural (buy ask / sell bid) | mid_slippage
        "slippage_pct_of_half_spread": 0.5,  # used by mid_slippage
        "extra_slippage_ticks": 0,         # added against you in both models
        "tick_size": 0.01,
        "commission_per_contract": 0.65,
        "commission_per_order": 0.0,
        "regulatory_fee_per_contract": 0.03,  # ORF/OCC/TAF approximation
        "commission_per_share": 0.0,
        "modeled_spread_pct": 0.03,        # when no real quote: full spread = 3% of theo (min 2 ticks)
        "exercise_policy": "exercise",     # exercise | close_at_intrinsic (for ITM longs at expiry)
        "early_assignment": "rational",    # rational | off  (simulation accounts: counterparties exercise early)
        "early_exercise_longs": False,     # apply the same rational rules to your own long options
    },
    "account_defaults": {
        "starting_capital": 100000.0,
        "allow_naked_calls": False,
        "short_put_mode": "cash_secured",  # cash_secured | reg_t
        "allow_constraint_override": False,
        "margin_mode": "reg_t_strategy",   # reg_t_strategy | reg_t_pooled | portfolio
    },
}
