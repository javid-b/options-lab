"""US equity market trading calendar (NYSE full-day holidays).

Rules implemented: New Year's Day, Martin Luther King Jr. Day, Presidents'
Day, Good Friday, Memorial Day, Juneteenth (from 2022), Independence Day,
Labor Day, Thanksgiving, Christmas, with Saturday->Friday / Sunday->Monday
observance. Early closes and one-off closures (e.g. national days of
mourning) are not modelled.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache


def _easter(y: int) -> date:
    a = y % 19
    b, c = divmod(y, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(y, month, day)


def _nth_weekday(y, m, weekday, n):
    d = date(y, m, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(y, m, weekday):
    d = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


@lru_cache(maxsize=64)
def us_market_holidays(year: int) -> frozenset:
    h = set()
    ny = date(year, 1, 1)
    if ny.weekday() != 5:  # NYSE does not observe on Fri Dec 31 when Jan 1 is Saturday
        h.add(_observed(ny))
    h.add(_nth_weekday(year, 1, 0, 3))      # MLK
    h.add(_nth_weekday(year, 2, 0, 3))      # Presidents
    h.add(_easter(year) - timedelta(days=2))  # Good Friday
    h.add(_last_weekday(year, 5, 0))        # Memorial
    if year >= 2022:
        h.add(_observed(date(year, 6, 19)))
    h.add(_observed(date(year, 7, 4)))
    h.add(_nth_weekday(year, 9, 0, 1))      # Labor
    h.add(_nth_weekday(year, 11, 3, 4))     # Thanksgiving
    h.add(_observed(date(year, 12, 25)))
    return frozenset(h)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in us_market_holidays(d.year)


def trading_days_after(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        d += timedelta(days=1)
        if is_trading_day(d):
            out.append(d)
    return out


def trading_days_between(start: date, end: date) -> int:
    """Number of trading days in (start, end]."""
    n, d = 0, start
    while d < end:
        d += timedelta(days=1)
        if is_trading_day(d):
            n += 1
    return n


def last_trading_day_on_or_before(d: date) -> date:
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d
