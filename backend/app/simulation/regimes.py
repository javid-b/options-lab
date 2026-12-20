"""Market regime presets for REAL-WORLD path simulation.

These describe how the underlying might actually move (physical measure).
They are deliberately separate from option *pricing*, which is risk-neutral
and only needs the implied volatility at each step.

Segment fields (applied for ``days`` trading days; ``None`` = rest of horizon)
    mu              expected annualised TOTAL return (price + dividends):
                    E[S_t] = S_0 exp((mu - q) t), jump compensator included.
                    0.12 = +12%/yr. Setting mu = r reproduces the risk-neutral drift.
    vol_mult        realised volatility = asset base vol x vol_mult
    iv_mult         implied-vol level mean-reverts toward initial IV x iv_mult
    jump_intensity  expected jumps per year (Merton), common to all assets
    jump_mean       mean log jump size (e.g. -0.05 ~ -5%)
    jump_std        std of log jump size
    mean_reversion  kappa (per year) pulling log price toward the segment's
                    starting level; 0 = pure random walk. Used for "sideways".
Shocks: deterministic gap on a given trading day: price_pct, iv_pts.
"""
from __future__ import annotations

import copy


def seg(days=None, mu=0.0, vol_mult=1.0, iv_mult=1.0, jump_intensity=0.0, jump_mean=0.0, jump_std=0.0,
        mean_reversion=0.0):
    return {"days": days, "mu": mu, "vol_mult": vol_mult, "iv_mult": iv_mult, "jump_intensity": jump_intensity,
            "jump_mean": jump_mean, "jump_std": jump_std, "mean_reversion": mean_reversion}


DEFAULT_IV_DYNAMICS = {"kappa": 6.0, "vol_of_vol": 0.6, "spot_vol_corr": -0.7, "jump_iv_beta": 1.0}

PRESETS = {
    "strong_bull": {"name": "Strong bull market", "segments": [seg(mu=0.35, vol_mult=0.9, iv_mult=0.85)],
                    "shocks": [], "description": "+35%/yr drift, slightly lower volatility, IV drifts lower."},
    "gradual_bull": {"name": "Gradual bull market", "segments": [seg(mu=0.12, vol_mult=1.0, iv_mult=0.95)],
                     "shocks": [], "description": "+12%/yr drift, normal volatility."},
    "sideways": {"name": "Sideways market",
                 "segments": [seg(mu=0.0, vol_mult=0.7, iv_mult=0.85, mean_reversion=8.0)], "shocks": [],
                 "description": "No drift, price mean-reverts to its starting level (half-life ~1 month), "
                                "volatility and IV subdued."},
    "gradual_bear": {"name": "Gradual bear market", "segments": [seg(mu=-0.15, vol_mult=1.25, iv_mult=1.2)],
                     "shocks": [], "description": "-15%/yr drift, higher volatility, IV rises."},
    "sudden_crash": {"name": "Sudden market crash",
                     "segments": [seg(days=10, mu=-0.6, vol_mult=2.5, iv_mult=2.0, jump_intensity=12,
                                      jump_mean=-0.04, jump_std=0.03),
                                  seg(mu=-0.05, vol_mult=1.6, iv_mult=1.5)],
                     "shocks": [{"day": 2, "price_pct": -0.10, "iv_pts": 0.15}],
                     "description": "-10% gap on day 2 with +15 IV points, two turbulent weeks with downside "
                                    "jumps, then elevated volatility."},
    "high_volatility": {"name": "High-volatility environment",
                        "segments": [seg(mu=0.0, vol_mult=2.0, iv_mult=1.8, jump_intensity=4, jump_mean=-0.02,
                                         jump_std=0.04)], "shocks": [],
                        "description": "Realised vol doubles, IV ~1.8x, occasional jumps both ways."},
    "volatility_collapse": {"name": "Volatility collapse",
                            "segments": [seg(mu=0.05, vol_mult=0.6, iv_mult=0.55)], "shocks": [],
                            "iv_dynamics": {"kappa": 15.0, "vol_of_vol": 0.3},
                            "description": "IV falls quickly to ~55% of its starting level; quiet, slightly "
                                           "rising market."},
    "recovery_after_crash": {"name": "Recovery after a crash",
                             "segments": [seg(days=10, mu=-0.3, vol_mult=2.0, iv_mult=1.8),
                                          seg(mu=0.6, vol_mult=1.1, iv_mult=1.0)],
                             "shocks": [{"day": 1, "price_pct": -0.12, "iv_pts": 0.15}],
                             "description": "-12% gap on day 1, two weeks of stress, then a strong recovery "
                                            "with normalising volatility."},
    "sudden_gap": {"name": "Sudden price gap", "segments": [seg(mu=0.05, vol_mult=1.0, iv_mult=1.0)],
                   "shocks": [{"day": 1, "price_pct": -0.08, "iv_pts": 0.05}],
                   "description": "Overnight gap on day 1 (default -8%, editable), otherwise normal market."},
    "markov_switching": {"name": "Regime-switching market (Markov)", "segments": [seg()], "shocks": [],
                         "model": "regime_switching",
                         "markov": {"states": [
                             {"name": "calm", "mu": 0.15, "vol_mult": 0.7, "iv_mult": 0.8},
                             {"name": "normal", "mu": 0.08, "vol_mult": 1.0, "iv_mult": 1.0},
                             {"name": "stress", "mu": -0.40, "vol_mult": 2.2, "iv_mult": 2.0, "jump_intensity": 8,
                              "jump_mean": -0.03, "jump_std": 0.03}],
                             "transition": [[0.985, 0.013, 0.002], [0.010, 0.980, 0.010], [0.000, 0.050, 0.950]],
                             "initial": 1},
                         "description": "Random switching between calm, normal and stress states (daily Markov "
                                        "transition matrix). Stress: falling prices, 2.2x volatility, IV x2, jumps. "
                                        "Expected stay: calm ~67 d, normal ~50 d, stress ~20 d."},
    "custom": {"name": "User-defined market", "segments": [seg(mu=0.08, vol_mult=1.0, iv_mult=1.0)], "shocks": [],
               "description": "Edit segments, shocks and IV dynamics freely."},
}


def preset(preset_id: str) -> dict:
    if preset_id not in PRESETS:
        raise KeyError(f"unknown regime {preset_id}")
    p = copy.deepcopy(PRESETS[preset_id])
    ivd = dict(DEFAULT_IV_DYNAMICS)
    ivd.update(p.pop("iv_dynamics", {}))
    p["iv_dynamics"] = ivd
    p["id"] = preset_id
    return p


def list_presets():
    return [{**preset(k), "id": k} for k in PRESETS]
