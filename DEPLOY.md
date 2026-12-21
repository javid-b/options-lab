# Publishing the backend (free tier)

Target set-up: **Render free web service** (runs the API and the desktop web UI from one Docker container)
+ **Neon free Postgres** (keeps your accounts, trades, strategies and results). The mobile app will call the
same API with the same access token, so desktop and phone share one portfolio.

Free-tier facts checked December 2026:

| | Render free web service | Neon free Postgres |
|---|---|---|
| Size | 512 MB RAM, 0.1 CPU | 1 GB storage, 100 compute-hours a month per project |
| Sleep | after 15 min without requests; the next request waits about 1 minute | compute pauses after 5 min idle; resumes in under a second |
| Disk | lost on every restart and redeploy (that is why the database is on Neon) | persistent, no expiry |
| Card | check during sign-up (Render's terms change; the free instance itself has no charge) | not required |

Render's own free Postgres is deleted 30 days after creation, so use Neon.

## What the server measured (one full CPU core, simulated data)
Memory peak 275 MB. Monte Carlo 10,000 paths 3 s; portfolio VaR 10,000 paths 2 s; 10-year backtest 2 s;
12-combination optimisation over 7 years 15 s; walk-forward over 10 years 71 s. On a 0.1-CPU instance, expect
these to take several times longer, up to about 10 times. This is why the free configuration caps grids at 12
combinations. Heavy optimisation is better run on your PC, or on Render Starter ($7/month, 0.5 CPU, no sleep).

## Steps (about 15 minutes)

### 1. Put the code in a private GitHub repository
Create an empty private repository (for example `options-lab`), then from the project folder:
```bash
git init && git add . && git commit -m "Options Lab"
git branch -M main
git remote add origin https://github.com/<you>/options-lab.git
git push -u origin main
```

### 2. Create the database on Neon
1. Sign up at neon.com, create a project. Pick the region closest to the Render region you will use
   (e.g. AWS Europe Frankfurt with Render Frankfurt).
2. Dashboard → **Connect** → choose the **direct** connection (not "pooled") → copy the string. It looks like
   `postgresql://user:password@ep-xxxx.eu-central-1.aws.neon.tech/neondb?sslmode=require`.
   The app creates its tables on first start.

### 3. Create the service on Render
1. Sign up at render.com with GitHub. **New → Blueprint** → select the repository. Render reads `render.yaml`.
2. Fill in the prompted values:
   * `OPTIONS_LAB_DB_URL` — the Neon string from step 2.
   * `OPTIONS_LAB_CORS_ORIGINS` — leave empty for now (only a browser build of the mobile app needs it).
   * `OPTIONS_LAB_TRADIER_KEY`, `OPTIONS_LAB_MASSIVE_KEY` — optional, see "Market data" below.
3. **Apply.** The first build takes several minutes. Then open `https://options-lab-api.onrender.com`
   (your service name may differ).
4. Service → **Environment** → copy the generated `OPTIONS_LAB_API_TOKEN`. Paste it into the sign-in screen.
   This token is the password to your data: keep it private. To change it, edit the value and redeploy.

Check: `https://<your-service>.onrender.com/api/meta` must show `"auth_required": true`.

## Market data on a server
Yahoo gives a cloud server share prices, history and dividends, but usually refuses it option chains (it returns an
empty list). Cboe's public delayed-quote files are also blocked from data-centre addresses, and the free plans of
Alpha Vantage, Massive and Market Data App do not include usable option chains. Tradier's free sandbox is limited to
US residents.

The server image therefore starts with **Settings → Market data → Option prices = Modelled**: real share price,
history and dividends; option prices computed by the app's model (see `ARCHITECTURE.md`, "Modelled option chains"),
labelled MODELLED everywhere, with no volume or open interest.

If the backend is later run on a computer at home (Docker or `start.sh`, reachable from the phone through a tunnel
such as Cloudflare Tunnel), switch Option prices to **Download from data provider** to use real Yahoo chains.
Provider keys (Tradier, Massive, ...) are set as environment variables on the server, never typed into the app.

## Environment variables
| Variable | Purpose |
|---|---|
| `OPTIONS_LAB_API_TOKEN` | required on a public server; every `/api` call except `/api/health` and `/api/meta` must send `Authorization: Bearer <token>` |
| `OPTIONS_LAB_DB_URL` (or `DATABASE_URL`) | Postgres connection string; `postgres://` and `postgresql://` forms are accepted |
| `OPTIONS_LAB_CORS_ORIGINS` | comma-separated browser origins allowed to call the API; native mobile apps do not need it |
| `OPTIONS_LAB_MAX_PATHS`, `OPTIONS_LAB_MAX_BACKTEST_YEARS`, `OPTIONS_LAB_MAX_OPT_COMBOS` | compute caps; larger requests are rejected with a message, never silently reduced |
| `OPTIONS_LAB_KEYS_FROM_ENV_ONLY` | `1` in the container: provider keys come from environment variables |
| `OPTIONS_LAB_<PROVIDER>_KEY` | provider keys (`TRADIER`, `MASSIVE`, `ALPHAVANTAGE`, `FMP`) |
| `OPTIONS_LAB_OPTIONS_SOURCE` | default for Option prices when not set in the app: `modelled` (server image) or `provider` |
| `OPTIONS_LAB_SERVE_FRONTEND` | `0` for an API-only server |
| `OPTIONS_LAB_API_DOCS` | `0` hides `/docs` and `/openapi.json` |

## Phone app
Open `https://<your-service>.onrender.com/m/` on the phone (phones opening the main address are sent there), sign in
with the same access token, then install it:
* iPhone (Safari): Share → **Add to Home Screen**.
* Android (Chrome): menu ⋮ → **Install app** / **Add to Home screen**.
It opens full-screen like an app and uses the same accounts and positions as the desktop version.

## Android app (APK)
`android/` is a small native app (a full-screen WebView of `/m/` on your server; no data stored in the app beyond the
sign-in token). GitHub Actions builds it when `android/` changes (or manually: Actions → Android APK → Run workflow)
and publishes the signed file to the branch `android-apk` as `OptionsLab.apk`, plus `build.log`.

Install: copy the APK to the phone, open it, allow "Install unknown apps" for the app you opened it with, install.
Updates: newer builds have a higher version number and the same signing key, so they install over the old one.
The signing key is `android/keystore/optionslab.p12` (password in `android/app/build.gradle`), kept in this private
repository for personal side-loading only; anyone with it could sign an update, so keep the repository private.
Server address: built in as the Render address; change it in the app (More → App settings, or the screen shown when
the server cannot be reached). Only https:// addresses are accepted.

## For a separate mobile client (API details)
* Base URL: `https://<your-service>.onrender.com/api`, header `Authorization: Bearer <token>`.
* `GET /api/meta` (no token) returns the API version, whether a token is required and the server's compute caps.
* The full API description is at `/openapi.json` (interactive at `/docs`).
* After about 15 idle minutes the first request takes about a minute. The app should show a "waking the server" state.

## Other options
* **Oracle Cloud Always Free VM** (2 Arm cores, 12 GB): always on, enough CPU for optimisation, real disk
  (SQLite works). A card is required for verification, free Arm capacity is often unavailable, and you manage the
  server yourself. `docker run -d -p 80:8000 -e OPTIONS_LAB_API_TOKEN=... options-lab` plus a TLS proxy.
* **Google Cloud Run**: generous free request quota but needs a billing account; same Docker image and Neon DB.
* Hugging Face Spaces and Koyeb changed their free plans during 2026 and are not recommended for this.
