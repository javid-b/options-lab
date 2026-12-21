# Feature status

Legend: ✅ implemented and tested · 🟡 partially implemented (limitation stated) · ⬜ outstanding

## Phase 1 — Functional options trading platform ✅
| Feature | Status | Notes |
|---|---|---|
| Ticker / company search (any provider-covered US stock or ETF) | ✅ | no hard-coded universe |
| Quote: price, change, volume, market cap, category | 🟡 | market cap is shown only where the provider supplies it (Yahoo, FMP) |
| Historical price chart (1M–5Y) | ✅ | |
| Provider abstraction, caching, rate limits, fallback, stale cache, data-quality labels, last-update time | ✅ | |
| Yahoo, Tradier, Massive, Alpha Vantage, FMP adapters | 🟡 | tested against documented response formats; live calls not verifiable from the build environment |
| Interactive Brokers adapter | ⬜ | needs TWS/Gateway; explained in ARCHITECTURE.md |
| Secure API-key storage (OS keychain, env vars, 0600 file fallback; never sent to browser) | ✅ | |
| Options chain with bid/ask/last/volume/OI/IV/Greeks, ITM/ATM/OTM, liquidity warnings, filters | ✅ | IV/Greeks computed by the app |
| BSM, American BAW, American binomial, Greeks, IV solver | ✅ | validated against Hull, Haug, QuantLib, Longstaff–Schwartz |
| Virtual account (configurable capital, multiple accounts) | ✅ | |
| BTO/STO/BTC/STC calls and puts, stock legs, multi-leg orders | ✅ | |
| Commissions, regulatory fees, bid/ask fills, slippage | ✅ | |
| Collateral: covered call, cash-secured put, spreads, naked (Reg-T), short stock | ✅ | strategy-level |
| Unlimited-loss acknowledgement; naked-call permission; configurable override | ✅ | |
| Strategy builder with 30 editable templates (all requested plus long stock and synthetics) | ✅ | |
| Max profit/loss (unlimited detection), breakevens, reward:risk, model POP, expected P&L, capital, ROC | ✅ | exact for single expiry; model estimate for multi-expiry |
| Payoff chart (expiration + today) | ✅ | |
| Scenario analysis: price grid × horizons, IV-shift grid, price+vol combinations, Chart A/B, live sliders | ✅ | |
| Save strategies; trade journal on entry | ✅ | |

## Phase 2 — Dynamic market and time simulation ✅
| Feature | Status | Notes |
|---|---|---|
| 10 market environments with editable segments, shocks, IV dynamics | ✅ | |
| GBM, Merton jumps, mean reversion (sideways), Heston stochastic vol, correlated assets | ✅ | |
| Markov regime-switching model | ⬜ | regimes are deterministic schedules |
| Reproducible seeds (per-path streams; horizon extension stable) | ✅ | |
| Monte Carlo 100–50,000 paths; all requested statistics and charts; leg contribution | ✅ | drawdown measured at valuation dates (≤ 30 + expirations), not daily |
| Fast-forward sessions: play/pause, 1×–100×, step day/week/month, jump to date/expiration/end, extend | ✅ | |
| Dynamic repricing every step (model at path price and IV) | ✅ | |
| Replay any Monte Carlo path in fast-forward | ✅ | |
| Trading inside a simulation; expiration/exercise/assignment during the simulation | ✅ | |

## Phase 3 — Strategy comparison ✅
| Feature | Status | Notes |
|---|---|---|
| Identical inputs and identical simulated paths across strategies | ✅ | |
| Capital, max P/L, breakevens, POP (user view + risk-neutral), expected P&L/ROC | ✅ | |
| P&L by price move, IV sensitivity, P&L over time, overlay charts, MC distributions | ✅ | |
| Six rankings, with loss size shown next to POP | ✅ | |
| Capital-constraint flag | ✅ | flags a strategy exceeding capital; does not auto-resize position |
| Save results | ✅ | |

## Phase 4 — Systematic backtesting ✅ (reconstructed option prices)
| Feature | Status | Notes |
|---|---|---|
| Rule builder: legs (delta / % OTM / ATM / $ offset), DTE target+range, monthly/weekly cycle, hold-shares (covered call) | ✅ | |
| Entry: frequency (daily/weekly/monthly/every N), max open, cooldown, IV min/max, IV-rank band, SMA trend filter | ✅ | |
| Exit: profit target, stop loss (% of premium), max holding days, exit at DTE, hold to expiry | ✅ | checked at daily closes only |
| Sizing: fixed, % of equity at max loss, % of equity as buying power; max exposure cap; buying-power check | ✅ | collateral fixed at entry |
| Six rule templates (put selling, long call, covered call, bull put spread, iron condor, long straddle) | ✅ | |
| Period presets (2018, 2020, 2022, 2023–24, 2018–24) and custom dates | ✅ | |
| Reconstructed option prices: pricing model + IV proxy (realised vol × premium, vol index e.g. ^VIX, constant) + put skew + modelled spread | ✅ | labelled RECONSTRUCTED everywhere |
| Historical rate series (^IRX) or constant; cash earns interest (toggle) | ✅ | |
| Actual historical option quotes (paid data) | ⬜ | adapter not built; would need a Massive options plan or Alpha Vantage premium |
| No look-ahead (decisions use data ≤ t; tested by altering future data) | ✅ | |
| Survivorship bias | 🟡 | warned; free providers only list current symbols |
| Dividends | 🟡 | constant yield (current trailing yield or user value) over whole period |
| Early assignment | ⬜ | backtests settle at expiry at intrinsic value (Phase 5 early exercise applies to simulation sessions) |
| Metrics: total/annualised return, Sharpe, Sortino, max DD + duration, win rate, avg win/loss, profit factor, expectancy, holding period, trades, capital utilisation, return on capital (ex-interest), time in market | ✅ | |
| Equity vs buy-and-hold, drawdown, monthly heatmap, trade outcome histogram, bull/bear/sideways breakdown, exit/skip log, trade list | ✅ | |
| Multi-rule comparison (identical period/capital/assumptions) | ✅ | |
| Parameter grid (≤ 300 combos), in-sample/out-of-sample split, walk-forward validation with base-rule benchmark | ✅ | |
| Saved rules and saved runs (backtests, comparisons, optimisations) | ✅ | |

## Phase 5 — Advanced portfolio and risk management ✅ (with stated approximations)
| Feature | Status | Notes |
|---|---|---|
| Portfolio Greeks, exposures by underlying/expiration/type | ✅ | |
| Expiration exercise/assignment with share delivery | ✅ | |
| Discrete dividends: provider history (Yahoo, Massive, simulated), projected schedule (median gap, last amount), escrowed-dividend binomial pricing | ✅ | projected dates are labelled `projected`; verified against Hull's discrete-dividend example |
| Dividend payment to stock holders / charge to short stock on ex-date (sessions) | ✅ | |
| Rational early assignment in simulation accounts: short ITM call the day before ex-date if dividend > time value; short ITM put when value ≈ intrinsic | ✅ | rule-based and deterministic, not random; settings → execution (`rational` / `off`, own longs optional) |
| Early-assignment risk on paper accounts | 🟡 | flagged (`dividend_assignment_risk`, deep ITM) with ex-date and dividend vs time value; paper accounts are not assigned early (a broker would do that) |
| Margin method per account: Reg-T per strategy, Reg-T pooled by underlying (cross-strategy covering), portfolio margin | ✅ | portfolio margin is a TIMS-style approximation (±15 % / −8 %…+6 % for broad index ETFs, 10 points, $37.50/contract minimum); no house add-ons or concentration charges |
| Pre-trade checks use the account-level requirement increment under the chosen method; pooled naked/unlimited-loss checks | ✅ | |
| Correlated stress test: benchmark move × IV shift, each underlying moves β × move | ✅ | instantaneous revaluation, IV shift applied to all options |
| Historical scenario replay (COVID crash, 2020 rebound, Feb 2018, Q4 2018, 2022, Aug 2024) using actual underlying returns and ^VIX relative change | ✅ | falls back to β × benchmark when a symbol has no history; IV change shows n/a when ^VIX is unavailable |
| Betas, realised vols, correlation matrix, beta-weighted delta | ✅ | ~1 year daily history |
| VaR / Expected Shortfall (95 %, 99 %) at 1 day, chosen horizon and 10 days: correlated MC with full repricing, plus delta-normal | ✅ | IV held constant; zero drift |
| Portfolio risk limits (margin utilisation, concentration, worst-case loss per underlying, dollar delta, vega, short contracts): status panel + optional pre-trade enforcement | ✅ | |
| Markov regime-switching path model (calm / normal / stress with transition matrix, per-state drift, vol, IV, jumps) | ✅ | stationary frequencies and reproducibility tested |
| Historical correlation between underlyings in simulations | ✅ | |
| IV surface dynamics in Monte Carlo: sticky-moneyness skew + term-structure scaling ((30d/T)^β) | ✅ | fast-forward sessions still use parallel per-asset IV shifts |
| Rolling, closing legs/strategies, adding legs, trade history, journal edit | ✅ | |

## Hosting (shared backend for desktop and mobile)
| Feature | Status | Notes |
|---|---|---|
| Docker image (API + desktop web UI), Render blueprint, deployment guide | ✅ | image build steps verified individually; Docker Hub was unreachable from the build environment, so the image itself was not built here |
| PostgreSQL (Neon) storage | ✅ | full test suite passes on PostgreSQL 16 |
| Access token on all `/api` routes, sign-in screen in the web UI | ✅ | single shared token, single user |
| CORS allow-list, `/api/meta`, OpenAPI at `/openapi.json` | ✅ | |
| Compute caps for small instances (reject, never reduce) | ✅ | |
| Multiple users / per-user accounts | ⬜ | one portfolio per server |

## Option prices without a quote source
| Feature | Status | Notes |
|---|---|---|
| Settings switch: download chains from provider / modelled from live share price | ✅ | server image defaults to modelled |
| Modelled chains: listing schedule, vol-index or realised-vol ATM level, term structure, skew, BAW prices, modelled spread | ✅ | labelled MODELLED; no volume/OI; inputs shown on the chain page |
| Real option quotes on the free cloud server | ⬜ | no free source reachable from a data centre for non-US users (see DEPLOY.md) |

## Mobile app (phone interface at /m/) — stages 1 and 2
Installable web app (Add to Home Screen) served by the same backend; same API, token and data as the desktop UI.
Shares the desktop data layer (API client, account store, formatting) and chart components.

| Feature | Status | Notes |
|---|---|---|
| Install as app (manifest, icons, standalone display), sign-in with access token, offline banner | ✅ | service worker caches the app shell only; prices/positions are never cached |
| Phones opening the desktop URL are sent to /m/; "Desktop version" / "Phone version" links remember the choice | ✅ | |
| Home: equity, P&L, buying power, collateral, max loss, portfolio Greeks, open strategies, recent trades | ✅ | |
| Market: search, quote with data label, price history 1M–5Y, ATM IV | ✅ | |
| Option chain: expirations, calls/puts, strike range, Greeks, tap strike → buy/sell into the strategy | ✅ | |
| Trade: templates, editable legs (type/side/qty/expiration/listed strike), natural/mid pricing, payoff chart, max P/L, breakevens, model POP, Greeks, collateral | ✅ | manual entry prices only on desktop |
| Order preview and submit: fills, costs, collateral, buying power, violations, unlimited-loss acknowledgement, override, journal | ✅ | same server-side checks as desktop |
| Portfolio: strategies and legs with marks, P&L, Greeks, flags; close leg (partial), roll leg, close strategy, add legs | ✅ | |
| Trade history; settings: option-prices source, margin method, short-put mode, naked calls, overrides | ✅ | |
| Scenario analysis: price/date/IV sliders, payoff at and before expiry, price × time grid with IV shift, price + vol combinations | ✅ | |
| Monte Carlo on the draft strategy or the account: regime presets, 100–50k paths (server cap applies), seed, IV dynamics; stats, histograms, percentile fans, leg contribution, single path | ✅ | custom regime editor (segments, shocks, Markov states, Heston) is desktop-only |
| Replay a Monte Carlo path in a fast-forward session | ✅ | |
| Fast-forward sessions: list, create (copy account or empty), play 1x–100x, +day/week/month, next expiry, end, extend; equity and price charts; positions with close; events naming the contract | ✅ | |
| Strategy comparison: market-view presets or chosen templates, optional draft; expected P&L, both POPs, capital, max P/L, expected shortfall, payoff overlay, rankings | ✅ | |
| Backtesting: run rule templates with editable DTE, delta, profit target, stop, exit DTE, contracts, period, capital, IV proxy; saved runs; full result view | ✅ | rule builder (entry filters, custom legs), rule comparison and optimisation/walk-forward are desktop-only |
| Portfolio risk: limits status, beta-weighted delta, VaR/ES 1/horizon/10 days + histogram, correlated stress, historical replays, betas | ✅ | risk-limit editing is desktop-only |
| Android app (APK, side-loaded): full-screen phone interface, launcher icon, Back button, offline/retry screen, server-address setting | ✅ | built by GitHub Actions; signature and manifest verified; not yet run on a physical device by me |
| iPhone native app | ⬜ | requires an Apple developer account ($99/year) and a Mac; use Add to Home Screen meanwhile |

## Known limitations
* 0DTE options are valued with a quarter-day remaining for IV and Greeks.
* American Greeks are finite differences on BAW (or read from the tree for the binomial model).
* Pure stock strategies report POP at "today" in the builder; the comparison lab evaluates them at the horizon.
* Portfolio margin is an approximation of the OCC/CBOE TIMS method. A broker's figure will differ (house add-ons, concentration, minimums).
* Stress tests and VaR hold implied volatility constant except for the explicit IV shift/^VIX change.
* Projected dividends assume the last declared amount and the usual payment interval; special dividends are not projected.
