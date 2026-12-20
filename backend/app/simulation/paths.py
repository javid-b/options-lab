"""Real-world market path generator.

Models
------
"gbm"     Geometric Brownian motion per regime segment, optional Merton jumps
          (common jump times across assets), optional log-price mean
          reversion (sideways), correlated across assets (Cholesky).
"heston"  Stochastic variance (full-truncation Euler, Lord et al. 2010):
          dv = kappa (theta_seg - v) dt + xi sqrt(v) dW_v, corr(dW_v, dW_S) = rho,
          with theta_seg = (base_vol x vol_mult)^2. Jumps/shocks/mean reversion
          still apply.

Implied volatility level (per asset)
    GBM:    dX = kappa_iv (iv0 x iv_mult - X) dt + eta sqrt(dt) dW_iv,
            corr(dW_iv, dW_S) = spot_vol_corr; on a jump X -= jump_iv_beta x J.
    Heston: X = sqrt(v) x iv0 / base_vol (implied tracks realised variance,
            preserving the initial implied/realised ratio).
Each option's IV moves additively with its asset's level: iv_leg(t) = iv_leg(0) + X(t) - X(0).

Reproducibility: every path has its own RNG stream seeded by (seed, path_index),
so path k is identical whether 100 or 50,000 paths are generated.
Time step: one trading day, dt = 1/252.
"""
from __future__ import annotations

import math
from datetime import date

import numpy as np
from scipy.special import ndtr

from .calendar import trading_days_after
from .regimes import DEFAULT_IV_DYNAMICS

DT = 1.0 / 252.0
IV_MIN = 0.03


def _segment_schedule(segments: list[dict], days: int) -> list[dict]:
    """Expand segments into a per-day list (day index 1..days)."""
    sched = []
    for s in segments:
        n = s.get("days")
        n = days - len(sched) if n is None else int(n)
        sched.extend([s] * max(n, 0))
        if len(sched) >= days:
            break
    while len(sched) < days:
        sched.append(segments[-1])
    return sched[:days]


def correlation_matrix(n: int, corr) -> np.ndarray:
    if corr is None:
        corr = 0.0
    if np.isscalar(corr):
        m = np.full((n, n), float(corr))
        np.fill_diagonal(m, 1.0)
    else:
        m = np.asarray(corr, float)
    # Make positive definite if needed (clip eigenvalues)
    w, v = np.linalg.eigh(m)
    if w.min() < 1e-10:
        w = np.clip(w, 1e-10, None)
        m = v @ np.diag(w) @ v.T
        d = np.sqrt(np.diag(m))
        m = m / np.outer(d, d)
    return m


def draw_shocks(seed: int, path_indices, days: int, n_assets: int):
    """Per-path independent streams, drawn day by day (one block of 3*n_assets+1
    normals per day) so extending the horizon never changes earlier days."""
    n = len(path_indices)
    width = 3 * n_assets + 1
    blk = np.empty((n, days, width), np.float64)
    for i, k in enumerate(path_indices):
        g = np.random.Generator(np.random.PCG64(np.random.SeedSequence([int(seed), int(k)])))
        blk[i] = g.standard_normal((days, width))
    na = n_assets
    return {"z": blk[:, :, :na], "ziv": blk[:, :, na:2 * na], "zj": blk[:, :, 2 * na:3 * na],
            "u": ndtr(blk[:, :, 3 * na])}


def draw_states(seed: int, path_indices, days: int, P: np.ndarray, initial: int) -> np.ndarray:
    """Markov regime sequence per path (state in force on each day), from a separate RNG stream
    (seed, path, 1) so regime draws never disturb the price shocks of other models."""
    cum = np.cumsum(P, axis=1)
    out = np.empty((len(path_indices), days), np.int64)
    for i, k in enumerate(path_indices):
        g = np.random.Generator(np.random.PCG64(np.random.SeedSequence([int(seed), int(k), 1])))
        u = g.random(days)
        st = initial
        for t in range(days):
            out[i, t] = st
            st = int(np.searchsorted(cum[st], u[t], side="right"))
            st = min(st, len(P) - 1)
    return out


def stationary(P) -> np.ndarray:
    P = np.asarray(P, float)
    w, v = np.linalg.eig(P.T)
    x = np.real(v[:, np.argmin(np.abs(w - 1))])
    return x / x.sum()


def simulate(config: dict, path_indices, start: date | None = None) -> dict:
    """Simulate paths. Returns spot (paths, days+1, assets) and iv (paths, days+1, assets) + dates."""
    assets = config["assets"]
    days = int(config["days"])
    seed = int(config.get("seed", 42))
    model = config.get("model", "gbm")
    na = len(assets)
    idx = list(path_indices)
    n = len(idx)
    S0 = np.array([a["spot"] for a in assets], float)
    base_vol = np.array([a.get("base_vol") or a.get("iv0") or 0.25 for a in assets], float)
    iv0 = np.array([a.get("iv0") or a.get("base_vol") or 0.25 for a in assets], float)
    q = np.array([a.get("div", 0.0) for a in assets], float)
    # Discrete dividends: price drops by the cash amount on the ex-date; the continuous
    # yield is then NOT also deducted from the drift (mu stays the expected total return).
    start_d = start or date.today()
    path_dates = [start_d] + trading_days_after(start_d, days)
    div_days: dict[int, list[tuple[int, float]]] = {}
    div_events = {a["symbol"]: [] for a in assets}
    for ai, a in enumerate(assets):
        for dv in a.get("dividends") or []:
            ex = date.fromisoformat(dv["date"]) if isinstance(dv["date"], str) else dv["date"]
            k = next((i for i, dd in enumerate(path_dates) if dd >= ex), None)
            if k is None or k == 0:
                continue
            div_days.setdefault(k, []).append((ai, float(dv["amount"])))
            div_events[a["symbol"]].append({"day": k, "date": path_dates[k].isoformat(), "amount": float(dv["amount"])})
        if a.get("dividends"):
            q[ai] = 0.0
    ivd = dict(DEFAULT_IV_DYNAMICS)
    ivd.update(config.get("iv_dynamics") or {})
    sched = _segment_schedule(config["segments"], days)
    shocks = {int(s["day"]): s for s in config.get("shocks", [])}
    C = correlation_matrix(na, config.get("correlation", 0.7))
    L = np.linalg.cholesky(C)
    sh = draw_shocks(seed, idx, days, na)
    z = sh["z"] @ L.T                                   # correlated price shocks
    rho_sv = float(ivd["spot_vol_corr"])
    z_iv = rho_sv * z + math.sqrt(max(1 - rho_sv ** 2, 0)) * sh["ziv"]
    hes = config.get("heston") or {}
    h_kappa, h_xi, h_rho = float(hes.get("kappa", 3.0)), float(hes.get("xi", 0.6)), float(hes.get("rho", -0.7))
    z_v = h_rho * z + math.sqrt(max(1 - h_rho ** 2, 0)) * sh["ziv"]

    states, RS = None, None
    if model == "regime_switching":
        mk = config.get("markov") or {}
        sts = mk.get("states") or []
        P = np.asarray(mk.get("transition"), float)
        if len(sts) < 2 or P.shape != (len(sts), len(sts)) or np.any(P < 0) or not np.allclose(P.sum(axis=1), 1):
            raise ValueError("regime_switching needs >= 2 states and a row-stochastic transition matrix")
        RS = {"mu": np.array([x.get("mu", 0.0) for x in sts], float),
              "vol_mult": np.array([x.get("vol_mult", 1.0) for x in sts], float),
              "iv_mult": np.array([x.get("iv_mult", 1.0) for x in sts], float),
              "lam": np.array([x.get("jump_intensity", 0.0) for x in sts], float),
              "jm": np.array([x.get("jump_mean", 0.0) for x in sts], float),
              "js": np.array([x.get("jump_std", 0.0) for x in sts], float)}
        states = draw_states(seed, idx, days, P, int(mk.get("initial", 0)))
    logS = np.tile(np.log(S0), (n, 1))
    X = np.tile(iv0, (n, 1))
    v = np.tile(base_vol ** 2, (n, 1))
    spot = np.empty((n, days + 1, na))
    iv = np.empty((n, days + 1, na))
    spot[:, 0] = S0
    iv[:, 0] = iv0
    anchor = logS.copy()
    prev_seg = None
    sqdt = math.sqrt(DT)
    for t in range(days):
        s = sched[t]
        if s is not prev_seg:
            anchor = logS.copy()
            prev_seg = s
        if states is not None:
            stt = states[:, t]
            mu, vm, ivm = RS["mu"][stt][:, None], RS["vol_mult"][stt][:, None], RS["iv_mult"][stt][:, None]
            lam, jm, js = RS["lam"][stt][:, None], RS["jm"][stt][:, None], RS["js"][stt][:, None]
            kappa_mr = 0.0
        else:
            mu, vm, ivm = s["mu"], s["vol_mult"], s["iv_mult"]
            lam, jm, js = s.get("jump_intensity", 0.0), s.get("jump_mean", 0.0), s.get("jump_std", 0.0)
            kappa_mr = s.get("mean_reversion", 0.0)
        kbar = np.exp(jm + 0.5 * np.square(js)) - 1.0
        p_jump = 1.0 - np.exp(-np.asarray(lam, float) * DT)
        lam_eff = p_jump / DT  # at most one jump per day (Bernoulli)
        if model == "heston":
            theta = (base_vol * vm) ** 2
            vp = np.maximum(v, 0.0)
            sig = np.sqrt(vp)
            v = v + h_kappa * (theta - vp) * DT + h_xi * np.sqrt(vp) * sqdt * z_v[:, t]
        else:
            sig = np.broadcast_to(base_vol * vm, (n, na))
        drift = (mu - q - 0.5 * sig ** 2 - lam_eff * kbar) * DT
        if kappa_mr:
            drift = drift - kappa_mr * (logS - anchor) * DT
        dlog = drift + sig * sqdt * z[:, t]
        J = np.zeros((n, na))
        if np.any(np.asarray(lam) > 0):
            pj = np.broadcast_to(p_jump, (n, 1))[:, 0] if np.ndim(p_jump) else p_jump
            jumped = sh["u"][:, t] < pj
            J = np.where(jumped[:, None], jm + js * sh["zj"][:, t], 0.0)
            dlog = dlog + J
        shock = shocks.get(t + 1)
        if shock:
            dlog = dlog + math.log(1.0 + float(shock.get("price_pct", 0.0)))
        logS = logS + dlog
        for ai, amt in div_days.get(t + 1, []):
            Sx = np.exp(logS[:, ai])
            logS[:, ai] = np.log(np.maximum(Sx - amt, Sx * 0.01))
        # implied vol level
        if model == "heston":
            X = np.sqrt(np.maximum(v, 0.0)) * (iv0 / base_vol)
        else:
            target = iv0 * ivm
            X = X + float(ivd["kappa"]) * (target - X) * DT + float(ivd["vol_of_vol"]) * X * sqdt * z_iv[:, t]
            X = X - float(ivd["jump_iv_beta"]) * J
        if shock:
            X = X + float(shock.get("iv_pts", 0.0))
            if model == "heston":
                v = (X * base_vol / iv0) ** 2
        X = np.maximum(X, IV_MIN)
        spot[:, t + 1] = np.exp(logS)
        iv[:, t + 1] = X
    return {"spot": spot, "iv": iv, "iv0": iv0, "dates": path_dates, "symbols": [a["symbol"] for a in assets],
            "path_indices": idx, "dividends": div_events, "states": states}


def single_path(config: dict, path_index: int, start: date | None = None) -> dict:
    res = simulate(config, [path_index], start)
    return {"dates": [d.isoformat() for d in res["dates"]],
            "spot": {s: res["spot"][0, :, i].tolist() for i, s in enumerate(res["symbols"])},
            "iv": {s: res["iv"][0, :, i].tolist() for i, s in enumerate(res["symbols"])},
            "iv0": {s: float(res["iv0"][i]) for i, s in enumerate(res["symbols"])},
            "dividends": res["dividends"], "path_index": path_index,
            "states": res["states"][0].tolist() if res.get("states") is not None else None}
