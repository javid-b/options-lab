# Options Lab — Options Trading Simulator & Strategy Research Platform

A local application for experimenting with US equity/ETF options using **virtual money only**:
build and trade multi-leg strategies, analyse price × time × volatility scenarios, simulate future
market regimes (Monte Carlo and day-by-day fast-forward), and compare strategies under identical
assumptions. It is not a brokerage and never places real orders.

Status: **Phases 1–5 implemented and tested** (see `FEATURES.md`). Backtests use RECONSTRUCTED option prices
(historical underlying + model + IV proxy). Portfolio margin is an approximation of the TIMS method.

---

## 1. Requirements

| Component | Version | Needed for |
|---|---|---|
| Python | 3.10 or newer (tested on 3.13) | running the app |
| Internet access | — | live market data (Yahoo / Tradier / Massive / …). The app also runs fully offline in *Simulated* mode. |
| Node.js 18+ | optional | only to modify the frontend (a pre-built frontend is included in `frontend/dist`) |

## 2. Install and start

**Windows:** double-click `start.bat` (or run it from a terminal).

**macOS / Linux:**
```bash
./start.sh
```

On first run the script creates `backend/.venv`, installs the Python dependencies, then starts the server and
opens **http://127.0.0.1:8000**. Later runs start immediately. Use another port with `PORT=8010 ./start.sh`
(Windows: `set PORT=8010` before `start.bat`).

Manual start (any OS):
```bash
cd backend
python -m venv .venv
.venv/bin/pip install -r requirements.txt          # Windows: .venv\Scripts\pip ...
.venv/bin/python -m uvicorn app.main:app --port 8000
```

## 3. First steps

1. **Settings → Data providers.** The default primary provider is *Yahoo Finance (yfinance)*: free, no key,
   delayed. For an official free source add a **Tradier sandbox token** (free developer account, 15-min delayed
   chains). For an offline demo select *Simulated (offline)* and use the `DEMO` instrument or define your own under
   *Simulated instruments*.
2. **Settings → Pricing & execution.** Set the **risk-free rate** to the current 3-month T-bill yield (default 4.00% is a placeholder assumption), and review commissions, fees and the fill model.
3. **Market Explorer** → search a ticker → **Options Chain** (click bids/asks to add legs) or **Strategy Builder**
   (load any of 30 templates, edit every leg).
4. Review risk/reward and **Scenario Analysis**, then **Submit trade** (an order preview shows fills, costs, collateral
   and any violations).
5. **Market Simulator**: run Monte Carlo on the draft strategy or the whole account, or start a **fast-forward session**
   (a sandbox copy of your account) and play the simulated future at 1×–100×.
6. **Strategy Comparison**: state an expectation (e.g. +10% in 30 days) and compare strategies on identical paths.
7. **Strategy Backtesting**: load a rule template (e.g. monthly put selling), pick a period (2020 crash, 2022 bear …),
   choose the IV proxy (^VIX for SPY works well with Yahoo), run, then compare rules or optimise with walk-forward.

## 4. Data and persistence

| Item | Location |
|---|---|
| Accounts, positions, trades, journal, saved strategies, sessions, saved results, settings | `data/options_lab.db` (SQLite) |
| Market-data cache | `data/market_cache.db` |
| API keys | OS keychain (Windows Credential Manager / macOS Keychain / Secret Service). Fallback: `data/secrets.json` (permission 0600) or environment variables `OPTIONS_LAB_<PROVIDER>_KEY` |

Back up by copying the `data/` folder. Override its location with `OPTIONS_LAB_DATA=/path`.
PostgreSQL: set `OPTIONS_LAB_DB_URL=postgresql+psycopg://user:pass@host/db` and `pip install psycopg[binary]`.

## 5. Phone app
The same server also serves a phone interface at `/m/` (installable from the browser: "Add to Home Screen").
Phones that open the main address are redirected there. It covers trading, portfolio, chain, scenarios,
Monte Carlo, fast-forward sessions, strategy comparison, backtests and portfolio risk; large editors (custom regimes,
backtest rule builder/optimiser, risk-limit and provider settings) stay in the desktop version. Source: `mobile/` (React + TypeScript, shares
`frontend/src/lib` and the chart components). Build: `cd mobile && npm install && npm run build`.

## 6. Publishing online

The backend can run on a server so that the desktop web UI and a mobile app share one portfolio. See
`DEPLOY.md` (Render free web service + Neon free Postgres, Docker image, access token, compute caps).

## 7. Tests

```bash
./run_tests.sh          # or: cd backend && python -m pytest tests/
```
175 tests (also run against PostgreSQL with `OPTIONS_LAB_TEST_DB_URL`): pricing against published reference values (Hull, Haug, QuantLib, Longstaff–Schwartz), strategy payoffs
and margin, provider adapters (recorded response formats, no network), the accounting identity, exercise/assignment,
the Merton jump-diffusion closed form, Monte Carlo consistency, reproducibility, backtest reference trades,
a no-look-ahead check, metrics against hand calculations, the optimiser/walk-forward, discrete-dividend pricing (Hull),
early exercise/assignment, margin methods, VaR against the delta-normal closed form, risk limits, regime switching,
IV surface dynamics, token auth/CORS/compute caps for hosting, and end-to-end API flows.

## 8. Developing the frontend

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173, proxies /api to the backend on :8000
npm run build      # writes frontend/dist, served by the backend
```

## 9. Important limitations

* All probabilities are **model estimates** under stated assumptions, not forecasts.
* Option prices in scenarios, simulations and fast-forward sessions are **theoretical** (risk-neutral model at the
  simulated implied volatility). Executions on paper accounts use real bid/ask when the provider supplies a
  two-sided quote; otherwise a modelled spread, labelled **MODEL**.
* Free Yahoo data is unofficial, delayed and for personal use only.
* The provider adapters were tested against documented response formats. They could not be exercised against the
  live services from the build environment, so the first live call happens on your machine. If an adapter fails, the
  error is shown and the next provider is tried.
* See `ARCHITECTURE.md` for methods and `FEATURES.md` for exactly what is and is not implemented.
