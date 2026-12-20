"""Database setup (SQLAlchemy 2.x).

SQLite by default. To migrate to PostgreSQL set OPTIONS_LAB_DB_URL, e.g.
postgresql+psycopg://user:pass@host/options_lab - models use only portable
column types (JSON is stored natively on PostgreSQL).
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text,
                        create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import DATA_DIR, DB_URL


def _utcnow():
    from datetime import timezone
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), default="paper")  # paper | simulation
    starting_capital: Mapped[float] = mapped_column(Float)
    cash: Mapped[float] = mapped_column(Float)
    clock_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # simulation accounts only
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    parent_account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    strategies: Mapped[list["Strategy"]] = relationship(back_populates="account", cascade="all, delete-orphan")


class Strategy(Base):
    """A position group (one strategy) inside an account."""
    __tablename__ = "strategies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    name: Mapped[str] = mapped_column(String(120))
    template_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    underlying: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="open")
    opened_at: Mapped[date] = mapped_column(Date)
    closed_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    entry_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    account: Mapped[Account] = relationship(back_populates="strategies")
    legs: Mapped[list["PositionLeg"]] = relationship(back_populates="strategy", cascade="all, delete-orphan")


class PositionLeg(Base):
    __tablename__ = "position_legs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategies.id"))
    kind: Mapped[str] = mapped_column(String(10))           # option | stock
    option_type: Mapped[str | None] = mapped_column(String(4), nullable=True)
    side: Mapped[str] = mapped_column(String(4))            # buy (long) | sell (short)
    quantity: Mapped[float] = mapped_column(Float)          # currently open
    quantity_initial: Mapped[float] = mapped_column(Float)
    strike: Mapped[float | None] = mapped_column(Float, nullable=True)
    expiration: Mapped[date | None] = mapped_column(Date, nullable=True)
    multiplier: Mapped[float] = mapped_column(Float, default=100.0)
    entry_price: Mapped[float] = mapped_column(Float)
    entry_iv: Mapped[float | None] = mapped_column(Float, nullable=True)
    symbol: Mapped[str] = mapped_column(String(20))
    contract_symbol: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|closed|expired|exercised|assigned
    realized_pnl: Mapped[float] = mapped_column(Float, default=0.0)
    opened_at: Mapped[date] = mapped_column(Date)
    closed_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    strategy: Mapped[Strategy] = relationship(back_populates="legs")


class Trade(Base):
    __tablename__ = "trades"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    strategy_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    leg_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trade_date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    action: Mapped[str] = mapped_column(String(12))   # BTO STO BTC STC BUY SELL EXERCISE ASSIGN EXPIRE
    kind: Mapped[str] = mapped_column(String(10))
    symbol: Mapped[str] = mapped_column(String(20))
    option_type: Mapped[str | None] = mapped_column(String(4), nullable=True)
    strike: Mapped[float | None] = mapped_column(Float, nullable=True)
    expiration: Mapped[date | None] = mapped_column(Date, nullable=True)
    quantity: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)
    multiplier: Mapped[float] = mapped_column(Float, default=100.0)
    commission: Mapped[float] = mapped_column(Float, default=0.0)
    fees: Mapped[float] = mapped_column(Float, default=0.0)
    slippage_cost: Mapped[float] = mapped_column(Float, default=0.0)
    cash_flow: Mapped[float] = mapped_column(Float, default=0.0)
    realized_pnl: Mapped[float] = mapped_column(Float, default=0.0)
    price_source: Mapped[str] = mapped_column(String(30), default="")
    data_quality: Mapped[str] = mapped_column(String(20), default="")
    note: Mapped[str] = mapped_column(Text, default="")


class JournalEntry(Base):
    __tablename__ = "journal"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(Integer)
    strategy_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    market_expectation: Mapped[str] = mapped_column(Text, default="")
    expected_holding_period: Mapped[str] = mapped_column(String(60), default="")
    expected_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_acceptable_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_result: Mapped[str] = mapped_column(Text, default="")
    lessons: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class SavedStrategy(Base):
    """A strategy definition saved from the builder (not a position)."""
    __tablename__ = "saved_strategies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    underlying: Mapped[str] = mapped_column(String(20))
    template_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    legs: Mapped[list] = mapped_column(JSON)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class SimulationSession(Base):
    __tablename__ = "simulation_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    account_id: Mapped[int] = mapped_column(Integer)          # the simulation (sandbox) account
    source_account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    config: Mapped[dict] = mapped_column(JSON)
    seed: Mapped[int] = mapped_column(Integer)
    path_index: Mapped[int] = mapped_column(Integer, default=0)
    day_index: Mapped[int] = mapped_column(Integer, default=0)
    path: Mapped[dict] = mapped_column(JSON)
    history: Mapped[list] = mapped_column(JSON, default=list)  # per-step portfolio snapshots
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class BacktestRule(Base):
    """A saved systematic trading rule (JSON definition, see backtest/rules.py)."""
    __tablename__ = "backtest_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    rule: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class SavedResult(Base):
    """Persisted Monte Carlo / comparison / scenario results."""
    __tablename__ = "saved_results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(160))
    config: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


def normalize_url(url: str) -> str:
    """Hosted Postgres services (Neon, Render, Supabase) hand out postgres:// or postgresql:// URLs;
    SQLAlchemy needs the driver named. We use psycopg 3."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def _json_default(o):
    import numpy as np
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (date, datetime)):
        return o.isoformat()
    raise TypeError(f"not JSON serialisable: {type(o).__name__}")


def _finite(o):
    import math
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o


def json_serializer(o) -> str:
    """Strict JSON for every backend: PostgreSQL rejects NaN/Infinity, so they are stored as null
    (SQLite used to accept them silently - same stored meaning: 'not available')."""
    import json
    return json.dumps(_finite(json.loads(json.dumps(o, default=_json_default))), allow_nan=False)


def make_engine(url: str = DB_URL):
    url = normalize_url(url)
    if url.startswith("sqlite:///"):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
    if url.startswith("sqlite"):
        eng = create_engine(url, connect_args={"check_same_thread": False}, future=True,
                            json_serializer=json_serializer)
    else:
        # Serverless Postgres (Neon) suspends when idle and drops connections: ping before use, recycle often.
        eng = create_engine(url, future=True, pool_pre_ping=True, pool_recycle=280, pool_size=5, max_overflow=5,
                            json_serializer=json_serializer)
    if url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _fk(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
    return eng


def init_db(engine):
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)
