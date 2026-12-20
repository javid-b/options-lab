"""Application state: settings, DB, market data service, contexts."""
from __future__ import annotations

import copy
import math
import threading
from datetime import date

import numpy as np
from sqlalchemy import select

from ..config import CACHE_PATH, DB_URL, DEFAULT_SETTINGS, SECRETS_FALLBACK
from ..db import Account, Setting, SimulationSession, init_db, make_engine
from ..marketdata.cache import Cache
from ..marketdata.secrets import SecretStore
from ..marketdata.service import MarketDataService
from ..portfolio.account import AccountService
from ..portfolio.context import LiveContext
from ..simulation.session import SessionManager, session_context


def deep_merge(base: dict, upd: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (upd or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k not in ("synthetic_instruments",
                                                                              "dividend_overrides"):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def clean(o):
    """Make a structure JSON-safe (numpy scalars, NaN/inf -> None, dates -> ISO)."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return f if math.isfinite(f) else None
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return clean(o.tolist())
    if isinstance(o, date):
        return o.isoformat()
    return o


class AppState:
    def __init__(self, db_url: str = DB_URL, cache_path=CACHE_PATH, secrets_path=SECRETS_FALLBACK,
                 use_keyring: bool = True, provider_factory=None):
        self.engine = make_engine(db_url)
        self.Session = init_db(self.engine)
        self.cache = Cache(cache_path)
        self.secrets = SecretStore(secrets_path, use_keyring=use_keyring)
        self.provider_factory = provider_factory
        self.lock = threading.RLock()
        with self.Session() as db:
            row = db.get(Setting, "app")
            stored = row.value if row else {}
        self.settings = deep_merge(DEFAULT_SETTINGS, stored)
        self.md = self._build_md()
        self._ensure_default_account()

    # ------------------------------------------------------------------
    def _build_md(self):
        return MarketDataService(self.settings["market_data"], self.secrets, self.cache,
                                 instruments=lambda: self.settings.get("synthetic_instruments", {}),
                                 rates=lambda: (self.settings["pricing"]["risk_free_rate"], 0.0),
                                 provider_factory=self.provider_factory)

    def save_settings(self, new: dict):
        with self.lock:
            self.settings = deep_merge(DEFAULT_SETTINGS, new)
            with self.Session() as db:
                row = db.get(Setting, "app")
                if row:
                    row.value = self.settings
                else:
                    db.add(Setting(key="app", value=self.settings))
                db.commit()
            self.md = self._build_md()

    def _ensure_default_account(self):
        with self.Session() as db:
            if not db.scalars(select(Account).where(Account.kind == "paper")).first():
                svc = AccountService(db, self.settings, lambda a: None)
                svc.create_account("Paper account", self.settings["account_defaults"]["starting_capital"])

    @property
    def r(self) -> float:
        return float(self.settings["pricing"]["risk_free_rate"])

    @property
    def model(self) -> str:
        return self.settings["pricing"]["model"]

    def live_context(self) -> LiveContext:
        return LiveContext(self.md, self.r, self.model, self.settings["execution"])

    def context_for(self, db, account: Account):
        if account.kind == "simulation":
            sess = db.scalars(select(SimulationSession).where(SimulationSession.account_id == account.id)).first()
            if sess is None:
                raise ValueError("simulation account has no session")
            return session_context(sess, self.settings)
        return self.live_context()

    def account_service(self, db) -> AccountService:
        return AccountService(db, self.settings, lambda a: self.context_for(db, a))

    def session_manager(self, db) -> SessionManager:
        return SessionManager(db, self.settings, lambda: self.account_service(db))
