# Architecture, methods and data limitations

## 1. Structure

```
options-lab/
├── backend/app/
│   ├── pricing/        BSM (European), CRR binomial (American, precise), Barone-Adesi–Whaley (American, vectorised),
│   │                   Greeks, scalar + vectorised implied-vol solvers, unified engine facade
│   ├── strategy/       Leg model, 30 templates, exact payoff analytics, POP, margin/collateral, scenario grids
│   ├── marketdata/     Provider interface, adapters (Yahoo, Tradier, Massive, Alpha Vantage, FMP, Simulated),
│   │                   SQLite cache, token-bucket rate limiter, keychain secret store, fallback service, chain enrichment
│   ├── portfolio/      Account engine (execution, costs, margin checks, close/roll, expiration, dividends,
│   │                   early exercise), margin methods, risk analytics (stress, scenarios, VaR/ES), risk limits
│   ├── simulation/     Trading calendar, regime presets, path generator (GBM/Merton/Heston/Markov regimes), Monte Carlo, sessions
│   ├── comparison/     Strategy Comparison Laboratory
│   ├── backtest/       Rules, historical series + IV proxies, backtest engine, metrics, optimiser/walk-forward
│   ├── api/            FastAPI routes, request schemas, application state
│   ├── db.py           SQLAlchemy models (SQLite default; PostgreSQL-ready)
│   └── main.py         App factory; serves the built frontend
├── backend/tests/      175 tests
└── frontend/src/       React + TypeScript (Vite), Recharts; 11 pages
```

The modules are independent. `pricing` imports nothing else from the app. `strategy` depends only on `pricing`.
`simulation` generates paths without any pricing and reprices through `pricing`. `marketdata` knows nothing about
accounts. Each can therefore be replaced or upgraded separately: a new provider is one class, a new path model is one
branch in `paths.simulate`, and a new pricing model is one entry in `pricing.engine`.

## 2. Pricing (risk-neutral valuation)

* Inputs: S, K, T (calendar days / 365), r (continuous), q (continuous dividend yield), σ (implied vol).
* **BSM** (analytic, with Greeks) for European options. **BAW** quadratic approximation (Haug 2nd ed. §3.1.3) is the
  default for US equity/ETF options, which are American style. **CRR binomial** (N/N+1 averaging) is used as the
  precise American reference.
* Greek units: delta per $1; gamma per $1; theta per calendar day; vega per 1 vol point; rho per 1% rate.
* Validation (tests): Hull Ex. 15.6 (4.76/0.81); Haug's Merton example (2.4648); Hull's Greeks example
  (Δ 0.522, Γ 0.066, Θ −4.31/yr, vega 12.1, ρ 8.91); Hull's 5-step tree (4.49); QuantLib EquityOption American put
  (FD 4.486289, BAW 4.459628); Longstaff–Schwartz Table 1; BAW within 1% / 3¢ of a 2,000-step tree; Greeks against
  finite differences; put–call parity; IV round trips.
* IV for chains: vectorised bisection on the American (BAW) model, solved from the bid/ask **mid**. Provider IV is
  used only when there is no two-sided quote. The app always computes its own Greeks; provider Greeks are stored
  alongside.
* A model price is never presented as a market quote. Every price carries a source (`market`, `model`, `simulated`,
  `settlement`) and a data-quality label.

## 3. Strategy analytics

* **Single expiration**: the payoff is piecewise linear with kinks only at strikes, so max profit, max loss and
  breakevens are computed exactly. Unlimited profit or loss is detected from the asymptotic slope (net calls + shares).
* **Multiple expirations** (calendars, diagonals): evaluated at the front expiration. Front legs are taken at
  intrinsic value and later legs are repriced with the model, so results are labelled as model estimates.
* **Probability of profit**: P(P&L > 0) at the evaluation date under a lognormal terminal distribution, with drift = r
  (risk-neutral) by default or a user real-world drift, and σ = |vega|-weighted leg IV by default. For single-expiry
  strategies it is integrated exactly over the breakeven intervals. It is **not** derived from delta. Expected P&L uses
  the same distribution.
* **Capital required** = buying-power effect = collateral requirement + net debit + fees.

### Collateral / margin (Reg-T strategy-based, CBOE Margin Manual)
Premiums move cash immediately; long options and stock are paid in full. The reserve held against short exposure is
calculated as follows:
covered call 0 · call/put spread = adverse strike width (the long must expire on or after the short) · cash-secured
put K×100 (default) or Reg-T naked put · naked call (20% S − OTM, min 10% S) + premium · short stock 150%.
Single-expiration strategies are capped at their worst-case expiration cash outflow; for example, an iron condor
needs only the wider wing. Naked calls are rejected unless enabled per account. Unlimited-loss positions require an
explicit acknowledgement. An account-level override exists, is off by default, and is recorded on the trade.
Not yet modelled (Phase 5): portfolio margin, covering across strategies, house surcharges.

## 4. Execution model (paper accounts)
* Natural fills by default (buy at ask, sell at bid). Alternatively mid + x% of the half-spread. Extra slippage can be
  added in ticks.
* Commission per contract and per order, regulatory fees per contract, and commission per share are all configurable.
* With no two-sided quote: theoretical price ± a modelled spread (default 3%, minimum 2 ticks), labelled MODEL.
* Accounting identity (tested): equity = cash + Σ units × mark = starting capital + realized (net of all costs) +
  unrealized.

### Expiration, exercise, assignment
OCC exercise-by-exception: options ITM by at least $0.01 are exercised (long) or assigned (short) with physical share
delivery. The option closes at intrinsic and the shares are booked at the settlement price; this is cash-equivalent to
delivery at the strike. Shares are netted against existing stock legs in the same strategy, so an assigned covered
call delivers its shares. OTM options expire worthless. An expiration that falls on a market holiday is settled on the
preceding trading day. Policy option: close ITM longs at intrinsic instead of exercising. Risk flags: short ITM legs,
early-assignment risk (extrinsic value < $0.10), assignment likely within 3 days.

## 5. Simulation (real-world dynamics), kept separate from pricing
* Daily steps on the NYSE trading calendar (dt = 1/252). Option time-to-expiry stays in calendar days.
* **GBM** per regime segment with expected total return μ (E[S_t] = S₀e^{(μ−q)t}), realised vol = base vol × multiplier,
  optional **Merton jumps** common to all assets (exact compensator), optional **log-price mean reversion**
  ("sideways"), and deterministic **shocks** (price gap + IV points).
* **Heston** stochastic variance (full-truncation Euler) as an alternative.
* **Implied-vol level** per asset: an OU process mean-reverting to IV₀ × regime multiplier, with proportional vol-of-vol,
  spot–vol correlation and a jump response. Under Heston, IV tracks √v. Each option's IV moves additively with its
  asset's level.
* Correlated assets via Cholesky (equicorrelation or a full matrix).
* **Reproducibility**: each path has its own RNG stream seeded by (seed, path index) and drawn day by day. Path *k* is
  therefore identical in a 100-path or a 50,000-path run, and extending a session's horizon does not change past days.
* Validation: GBM moments, correlation, Merton closed-form European price (within 4 standard errors), shock
  exactness, mean-reversion dispersion, IV target convergence, Heston variance mean reversion, analytic vs simulated POP.

### Monte Carlo
Batches of 5,000 paths. Legs are revalued with the pricing model at up to N valuation dates plus every expiration.
Legs that expire before the horizon are settled at intrinsic and held as cash. Outputs: mean (with standard error),
median, percentiles, POP with standard error, P(loss > 10%/25% of capital), drawdown distribution, histograms,
percentile fans, per-leg contribution, and selectable sample paths. Any path can be replayed in fast-forward.

### Fast-forward sessions
A session owns a **simulation account** (a sandbox). Copied positions are re-based at current marks. Each step reprices
every position, settles expirations and stores a snapshot. Trading inside a session uses the same account engine.
Controls: play/pause, 1×–100×, +day/+week/+month, jump to date, next expiration, end, extend.

## 6. Advanced portfolio and risk (Phase 5)

### Dividends and early exercise
Dividend history comes from the provider (Yahoo, Massive) or the synthetic schedule. Future ex-dates are projected:
median gap of the last ≤ 8 intervals snapped to 30/91/182/365 days, last amount, suspended after 550 days without a
payment. American options with discrete dividends are priced on a binomial tree with the escrowed-dividend method
(S* = S − PV(dividends)); the Black approximation is available for comparison. In simulation sessions the daily order is:
pay dividends for today's ex-date → early exercise/assignment ahead of tomorrow's ex-date → expirations. The early
exercise rule: an ITM call is exercised when the dividend exceeds its remaining time value; an ITM put when its value is
within $0.01 of intrinsic. Paper accounts receive the same analysis as a risk flag only.

### Margin methods
* **Reg-T per strategy** — each strategy is margined alone (CBOE Margin Manual rules, §3).
* **Reg-T pooled** — all legs on one underlying are re-paired: shares and long options in one strategy can cover
  shorts in another. Naked and unlimited-loss checks are applied to the pooled position.
* **Portfolio margin (approximation)** — positions on each underlying are revalued at 10 equally spaced price points
  over ±15 % (−8 %…+6 % for broad-based index ETFs); requirement = largest loss, with a minimum of $37.50 per contract
  when there is short exposure. Not modelled: house add-ons, concentration charges, vol shifts in the scan.
Order preview uses the change in the account-level requirement under the selected method.

### Risk analytics
Daily log returns over ~1 year give vols, correlations and betas to a chosen benchmark. Stress: benchmark move m,
each underlying moves β·m, plus an IV shift; options revalued instantly. Historical scenarios apply each underlying's
actual return over the window (β × benchmark if missing) and the relative ^VIX change to every IV. VaR/ES: correlated
lognormal moves (zero drift, historical covariance), full repricing at the horizon date with IV constant; the
delta-normal figure is reported alongside. Tested: a pure stock position's MC VaR matches the delta-normal value.

### Risk limits
Optional per-account limits on margin utilisation, single-underlying concentration and worst-case loss, net dollar
delta, net vega and short contracts. Status is always shown; when enforcement is on, an order that breaches a limit is
rejected (overridable only if the account allows constraint overrides).

### Regime switching and IV surface dynamics
A Markov chain over states (each with drift, vol multiplier, IV multiplier, jumps) is drawn per path from a separate
RNG stream, so price draws are unchanged by the state sequence. In Monte Carlo, option IVs can follow a
sticky-moneyness surface instead of parallel shifts: each leg keeps its entry IV plus the change in a stylised surface
σ(X, S, K, T) = X·(1 − skew·k + 0.25·skew·k²), k = ln(K/S)/√T, evaluated at the new spot, time and level. The level
change is scaled by (30 d / max(T, 7 d))^β so short-dated IV moves more. Fast-forward sessions keep parallel shifts.

## 7. Strategy comparison
Every candidate is evaluated with the same spot, horizon, expectation and capital, and on the **same simulated paths**.
The expectation distribution is lognormal with E[S_H] = S₀(1 + move) at the stated volatility, and the Monte Carlo
regime is built to match it. Metrics: capital, max P/L, breakevens, POP (your view and risk-neutral), expected P&L and
ROC, P&L by price move, IV sensitivity (at mid-horizon), P&L over time, MC P5 / expected shortfall / distribution.
Rankings cover six criteria. Risk/reward = E[P&L] / |expected shortfall of the worst 5%|.

## 8. Backtesting (Phase 4)
* **Prices are reconstructed**: underlying daily closes from the provider + the pricing model + an IV proxy
  (rolling realised vol x multiplier, a volatility index such as ^VIX / 100 x multiplier, or a constant) + a put skew
  (same surface as the simulated provider) + modelled spread (full spread = max(min $, % of mid)). Not actual quotes.
* **Timing**: one decision point per day at the close. Exits are evaluated first, then entries; fills at that close.
  Indicators (realised vol, IV rank, SMA, regime) use data <= t only. A test changes all data after a date and checks that
  equity and every earlier entry are unchanged.
* **Trade lifecycle**: expiration chosen from standard monthly (3rd Friday) or weekly expirations, holiday-adjusted,
  nearest the target DTE inside the band. Strikes from a standard grid. Each trade's daily value path is computed in
  one vectorised pass; the first day an exit rule fires (at the close) closes it at natural prices; at expiration it
  settles at intrinsic (cash-equivalent to exercise/assignment + liquidation). Covered calls buy/sell 100 shares per
  contract with the trade (equivalent to continuous holding when stock commissions are zero); dividends accrue at the
  constant yield.
* **Capital**: collateral from the strategy margin module at entry (held constant); entries skipped when buying power
  or the exposure cap would be breached. Idle cash (incl. put collateral) earns the rate series when enabled, and the
  results separate options P&L from interest.
* **Metrics**: Sharpe/Sortino on daily equity returns vs the average rate (undefined for zero-variance series), CAGR,
  drawdown + duration, trade statistics, monthly returns, regime breakdown (trailing 63-day return > +5% bull,
  < -5% bear), buy-and-hold benchmark (price only).
* **Optimisation**: grid over DTE, delta, profit target, stop, max hold, exit DTE (max 300 combinations). Split mode
  ranks on in-sample only and reports out-of-sample results, the IS winner's OOS rank and the IS/OOS score correlation.
  Walk-forward re-optimises on each training window and chains the unseen test windows, against the un-optimised rule.

## 9. Modelled option chains (Settings → Market data → Option prices)
Two modes. **Download**: chains come from the provider chain (Yahoo, Tradier, ...). **Modelled**: for environments
where no option quotes can be obtained (Yahoo refuses option data to cloud servers). Inputs that remain real: share
price, daily history, dividends, Cboe volatility indices. Modelled parts:
* expirations: weekly Fridays (8), monthly third Fridays (12), January LEAPS (+1, +2 years), daily for SPY/QQQ/IWM;
  holiday Fridays move to the prior trading day; whether a symbol actually lists options is not known;
* 30-day ATM IV: ^VIX (S&P 500 ETFs), ^VXN (QQQ), ^RVX (IWM), ^VXD (DIA); otherwise
  (0.6·RV20 + 0.4·RV60) × 1.10; long-run level RV252 × 1.10; bounds 5 %–250 %;
* term structure σ(T) = σ_LR + (σ_30 − σ_LR)·min(√(30/days), 2.5);
* smile σ(K) = σ_ATM·(1 − s·k + 0.25·s·k²), k = ln(K/F)/√T, s = 0.15 for index ETFs, 0.08 otherwise;
* strikes on the standard increments ($0.5/$1/$5/$10 by price), ±max(20 %, 4σ√T), at most ~120 per side;
* price: BAW American with the projected dividend yield; bid/ask = mid ∓ (1.5 % of mid + $0.01), rounded outward;
* volume, open interest: null.
Responses carry quality `modelled` and the parameters used (`model`), shown on the Options Chain page. Fills,
marks and P&L on such chains are therefore model-based. The Simulated provider keeps its own model and ignores this
setting.

## 10. Phone interface (`mobile/`, served at `/m/`)
A second React app built with base `/m/`. It imports `@shared/*` from `frontend/src` (API client, account/draft store,
formatting, chart components, sign-in gate), so the phone and desktop interfaces cannot compute or label anything
differently: all numbers come from the same API endpoints. FastAPI serves `mobile/dist` at `/m/` (SPA fallback,
`no-cache` on the shell, files confined to the dist folder) before the desktop catch-all. The service worker caches
only the app shell; `/api` requests always go to the server. Account selection and the strategy draft are kept per
device in browser storage.

## 11. Market data providers (pricing re-checked December 2026)

| Provider | Stocks/ETFs | Option chains | Greeks/IV | History | Cost | Notes |
|---|---|---|---|---|---|---|
| Yahoo (yfinance) | broad US | yes, delayed | IV only | yes | free | unofficial; may break; personal use |
| Tradier | broad US | yes | ORATS Greeks (hourly, production) | yes | sandbox free (15-min delayed); real-time for Tradier Brokerage account holders | recommended official free source |
| Massive (formerly Polygon.io) | broad US | paid options plan | yes (snapshot) | yes | stocks Basic $0 (EOD, 5/min), Starter $29, Developer $79, Advanced $199/month; options billed separately | historical option data on paid plans |
| Alpha Vantage | US | premium only | yes | compact on free | free 25 req/day; premium $49.99–$249.99/month | |
| FMP | US | **no** | — | yes | free ~250 req/day | underlying data only |
| Interactive Brokers | — | — | — | — | funded IBKR Pro account + OPRA L1 (about $1.50/month, waivable) | **not implemented**: needs TWS/IB Gateway running locally |
| Simulated | user-defined synthetic instruments | model-generated | model | synthetic | free | labelled SIMULATED; never a fallback for real symbols |

Provider prices change. Confirm on the vendors' pricing pages before subscribing.

Service behaviour: primary → fallbacks (only those supporting the capability and holding a key) → stale cache, flagged
STALE. TTLs: quotes 30 s, chains 60 s, expirations 1 h, history 6 h, search 7 d. Per-provider token-bucket rate limits,
with daily caps where they apply.

### Data limitations
* Free sources do not provide comprehensive real-time option data. Yahoo is delayed; Tradier is real-time only for
  brokerage accounts.
* Historical option **quotes** need a paid source. Phase 4 backtests will use RECONSTRUCTED prices (historical
  underlying + model + volatility estimate) unless such a source is configured, and will label them as such.
* Dividends are modelled as a continuous yield (trailing 12-month cash dividends / price, or a user override).
  Discrete-dividend early-exercise timing is not modelled.
* Adjusted (non-100) contract multipliers are carried when the provider reports them; Yahoo does not report the
  deliverable.
