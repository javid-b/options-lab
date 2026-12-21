"""Hosted-deployment features: token auth, CORS, compute caps, Postgres URL handling, strict JSON storage."""
import json
import math

import pytest
from fastapi.testclient import TestClient

from conftest import fresh_db_url
from app import config
from app.api.state import AppState
from app.db import json_serializer, normalize_url
from app.main import create_app

TOKEN = "test-token-123"


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("deploy")
    st = AppState(db_url=fresh_db_url(f"sqlite:///{d / 'db.sqlite'}"), cache_path=d / "cache.db",
                  secrets_path=d / "secrets.json", use_keyring=False)
    s = st.settings
    s["market_data"]["primary"] = "simulated"
    st.save_settings(s)
    return TestClient(create_app(st, api_token=TOKEN, cors_origins=["https://app.example.com"]))


def test_open_endpoints_need_no_token(client):
    assert client.get("/api/health").json() == {"ok": True}
    m = client.get("/api/meta").json()
    assert m["auth_required"] is True and m["api_version"] == config.API_VERSION


def test_token_required(client):
    r = client.get("/api/accounts")
    assert r.status_code == 401 and r.json()["code"] == "auth_required"
    assert client.get("/api/accounts", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/accounts", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200
    assert client.get("/api/accounts", headers={"X-API-Key": TOKEN}).status_code == 200


def test_cors_preflight_and_headers(client):
    r = client.options("/api/accounts", headers={"Origin": "https://app.example.com",
                                                 "Access-Control-Request-Method": "GET",
                                                 "Access-Control-Request-Headers": "authorization"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "https://app.example.com"
    # CORS headers are present on 401 too, so a browser client can read the error
    r = client.get("/api/accounts", headers={"Origin": "https://app.example.com"})
    assert r.status_code == 401 and r.headers.get("access-control-allow-origin") == "https://app.example.com"
    r = client.get("/api/health", headers={"Origin": "https://evil.example.org"})
    assert "access-control-allow-origin" not in r.headers


def test_no_token_configured_means_open(tmp_path):
    st = AppState(db_url=f"sqlite:///{tmp_path / 'o.db'}", cache_path=tmp_path / "c.db",
                  secrets_path=tmp_path / "s.json", use_keyring=False)
    c = TestClient(create_app(st, api_token="", cors_origins=[]))
    assert c.get("/api/meta").json()["auth_required"] is False
    assert c.get("/api/accounts").status_code == 200


def test_compute_caps_reject_not_reduce(client, monkeypatch):
    monkeypatch.setattr(config, "MAX_MC_PATHS", 500)
    monkeypatch.setattr(config, "MAX_BACKTEST_YEARS", 2)
    monkeypatch.setattr(config, "MAX_OPTIMIZE_COMBOS", 4)
    h = {"Authorization": f"Bearer {TOKEN}"}
    r = client.post("/api/sim/montecarlo", json={"account_id": 1, "n_paths": 1000}, headers=h)
    assert r.status_code == 400 and "at most 500" in r.json()["detail"]
    r = client.post("/api/backtest/run", json={"rule": {"symbol": "DEMO", "template": "monthly_put_selling"},
                                               "start": "2020-01-02", "end": "2024-01-02"}, headers=h)
    assert r.status_code == 400 and "at most 2" in r.json()["detail"]
    r = client.post("/api/backtest/optimize", json={"rule": {"symbol": "DEMO"}, "grid": {"dte_target": [30, 45, 60],
                    "delta_target": [0.2, 0.3]}, "start": "2023-01-02", "end": "2024-01-02"}, headers=h)
    assert r.status_code == 400 and "6 parameter combinations" in r.json()["detail"]


def test_keys_env_only(client, monkeypatch):
    monkeypatch.setattr(config, "KEYS_FROM_ENV_ONLY", True)
    r = client.put("/api/settings/keys/tradier", json={"key": "abc"}, headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 400 and "OPTIONS_LAB_TRADIER_KEY" in r.json()["error"]


def test_normalize_url():
    assert normalize_url("postgres://u:p@h/db?sslmode=require") == "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert normalize_url("postgresql://u@h/db") == "postgresql+psycopg://u@h/db"
    assert normalize_url("postgresql+psycopg://u@h/db") == "postgresql+psycopg://u@h/db"
    assert normalize_url("sqlite:///x.db") == "sqlite:///x.db"


def test_json_serializer_is_strict():
    import numpy as np
    out = json.loads(json_serializer({"a": float("nan"), "b": [np.float64(1.5), float("-inf")], "c": np.int64(3)}))
    assert out == {"a": None, "b": [1.5, None], "c": 3}


def test_mobile_app_served_and_confined(client):
    from app.config import MOBILE_DIST
    if not MOBILE_DIST.exists():
        pytest.skip("mobile app not built")
    r = client.get("/m/")
    assert r.status_code == 200 and "Options Lab" in r.text and r.headers.get("cache-control") == "no-cache"
    assert client.get("/m/portfolio").text == r.text                      # client-side routes -> app shell
    assert client.get("/m/manifest.webmanifest").json()["start_url"] == "/m/"
    assert client.get("/m/sw.js").status_code == 200
    # path traversal cannot read files outside the built app
    leak = client.get("/m/..%2f..%2fbackend%2fapp%2fconfig.py")
    assert leak.status_code == 200 and "API_TOKEN" not in leak.text
    # the shell needs no token; the API still does
    assert client.get("/api/accounts").status_code == 401
