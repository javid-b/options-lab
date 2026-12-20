"""Dividend schedules: history from the provider, projected forward.

Projection: the typical interval between recent ex-dates (median of the last
up-to-8 intervals, snapped to monthly/quarterly/semi-annual/annual) and the
most recent amount are repeated from the last ex-date until the horizon.
Projected entries are labelled "projected"; companies can change or cancel
dividends at any time.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import median

FREQS = [(30, "monthly"), (91, "quarterly"), (182, "semi-annual"), (365, "annual")]


def project_dividends(history: list[dict], today: date, horizon_days: int = 730) -> dict:
    h = sorted(({"ex_date": date.fromisoformat(x["ex_date"]) if isinstance(x["ex_date"], str) else x["ex_date"],
                 "amount": float(x["amount"])} for x in history if x.get("amount")), key=lambda x: x["ex_date"])
    if not h:
        return {"frequency": None, "interval_days": None, "projected": [], "last": None}
    last = h[-1]
    # A dividend payer that has not paid for > 1.5 years is treated as suspended
    if (today - last["ex_date"]).days > 550:
        return {"frequency": "suspended?", "interval_days": None, "projected": [], "last": _iso(last)}
    if len(h) >= 2:
        tail = h[-9:]
        gaps = [(b["ex_date"] - a["ex_date"]).days for a, b in zip(tail[:-1], tail[1:])]
        raw = median(gaps)
        interval, freq = min(FREQS, key=lambda f: abs(f[0] - raw))
    else:
        interval, freq = 365, "annual (single observation)"
    out, d = [], last["ex_date"]
    while True:
        d = d + timedelta(days=interval)
        if d > today + timedelta(days=horizon_days):
            break
        if d > today:
            out.append({"ex_date": d.isoformat(), "amount": last["amount"], "status": "projected"})
    return {"frequency": freq, "interval_days": interval, "projected": out, "last": _iso(last)}


def _iso(x):
    return {"ex_date": x["ex_date"].isoformat(), "amount": x["amount"]}
