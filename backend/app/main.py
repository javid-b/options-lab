"""FastAPI application entry point.

Run:  python -m uvicorn app.main:app --port 8000   (from the backend/ folder)
"""
from __future__ import annotations

import hmac
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from .api.backtest_routes import router as backtest_router
from .api.routes import router
from .api.state import AppState, clean
from . import config
from .config import FRONTEND_DIST, MOBILE_DIST
from .marketdata.base import AuthError, ProviderError, RateLimited, SymbolNotFound
from .portfolio.account import OrderRejected

log = logging.getLogger("options_lab")


OPEN_PATHS = {"/api/health", "/api/meta"}


def _token_ok(request: Request, token: str) -> bool:
    got = None
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        got = auth[7:].strip()
    got = got or request.headers.get("x-api-key")
    return bool(got) and hmac.compare_digest(got.encode(), token.encode())


def create_app(state: AppState | None = None, api_token: str | None = None,
               cors_origins: list[str] | None = None) -> FastAPI:
    token = api_token if api_token is not None else config.API_TOKEN
    origins = cors_origins if cors_origins is not None else config.CORS_ORIGINS
    docs = config.SHOW_API_DOCS
    app = FastAPI(title="Options Lab API", version=config.API_VERSION,
                  description="Options trading simulator & strategy research platform (virtual money only). "
                              "Send `Authorization: Bearer <token>` when the server has a token configured.",
                  docs_url="/docs" if docs else None, redoc_url=None, openapi_url="/openapi.json" if docs else None)
    app.state.app = state or AppState()
    app.state.auth_required = bool(token)

    @app.middleware("http")
    async def _auth(request: Request, call_next):
        path = request.url.path
        if token and path.startswith("/api") and path not in OPEN_PATHS and request.method != "OPTIONS":
            if not _token_ok(request, token):
                return JSONResponse(status_code=401, content={"error": "authentication required",
                                                              "code": "auth_required"},
                                    headers={"WWW-Authenticate": "Bearer"})
        return await call_next(request)

    if origins:
        # Added after the auth middleware so it wraps it: CORS headers are present on 401 responses too.
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=False,
                           allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                           allow_headers=["Authorization", "Content-Type", "X-API-Key"], max_age=600)
    app.include_router(router)
    app.include_router(backtest_router)

    @app.exception_handler(OrderRejected)
    async def _rej(_: Request, e: OrderRejected):
        return JSONResponse(status_code=422, content=clean({"error": str(e), "details": e.details}))

    @app.exception_handler(SymbolNotFound)
    async def _nf(_: Request, e: SymbolNotFound):
        return JSONResponse(status_code=404, content={"error": str(e)})

    @app.exception_handler(RateLimited)
    async def _rl(_: Request, e: RateLimited):
        return JSONResponse(status_code=429, content={"error": str(e)})

    @app.exception_handler(AuthError)
    async def _auth(_: Request, e: AuthError):
        return JSONResponse(status_code=401, content={"error": str(e)})

    @app.exception_handler(ProviderError)
    async def _pe(_: Request, e: ProviderError):
        return JSONResponse(status_code=502, content={"error": str(e)})

    @app.exception_handler(ValueError)
    async def _ve(_: Request, e: ValueError):
        return JSONResponse(status_code=400, content={"error": str(e)})

    @app.exception_handler(KeyError)
    async def _ke(_: Request, e: KeyError):
        return JSONResponse(status_code=400, content={"error": f"missing or unknown key: {e}"})

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/meta")
    def meta():
        """Unauthenticated description of the server for clients (desktop web UI, mobile app)."""
        return {"name": "Options Lab", "api_version": config.API_VERSION, "auth_required": bool(token),
                "virtual_money_only": True,
                "limits": {"max_mc_paths": config.MAX_MC_PATHS, "max_backtest_years": config.MAX_BACKTEST_YEARS,
                           "max_optimize_combos": config.MAX_OPTIMIZE_COMBOS},
                "keys_from_env_only": config.KEYS_FROM_ENV_ONLY}

    NO_CACHE = {"Cache-Control": "no-cache"}   # app shell & service worker: always revalidate so updates arrive

    if config.SERVE_FRONTEND and MOBILE_DIST.exists():
        # Phone interface (installable web app). Registered before the desktop catch-all.
        @app.get("/m")
        def mobile_root():
            return RedirectResponse("/m/")

        @app.get("/m/{path:path}")
        def mobile(path: str):
            f = (MOBILE_DIST / path).resolve()
            if path and f.is_file() and MOBILE_DIST.resolve() in f.parents:
                hashed = path.startswith("assets/")
                return FileResponse(f, headers=None if hashed else NO_CACHE)
            return FileResponse(MOBILE_DIST / "index.html", headers=NO_CACHE)

    if config.SERVE_FRONTEND and FRONTEND_DIST.exists():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

        @app.get("/{path:path}")
        def spa(path: str):
            f = (FRONTEND_DIST / path).resolve()
            if path and f.is_file() and FRONTEND_DIST.resolve() in f.parents:
                return FileResponse(f)
            return FileResponse(FRONTEND_DIST / "index.html", headers=NO_CACHE)
    return app


_app = None


def __getattr__(name):
    # Lazily create the default application so importing this module (e.g. in
    # tests) does not open the default database. `uvicorn app.main:app` works.
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)
