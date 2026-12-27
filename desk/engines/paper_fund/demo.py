"""A synthetic market, so anyone can watch the desks work before getting a key. No real price in here."""
from __future__ import annotations

import datetime as dt
import math
import random
from pathlib import Path

from .lake import Lake

SHARES, DAYS = 240, 330
FUND = '''
name = "demo"
market = "us"
capital = 100000
benchmark = "SPY"
restricted = []
[universe]
top = 200
min_price = 5.0
[pods]
momentum = 0.6
earnings_drift = 0.4
[overlay]
long_yield = "US10Y.GBOND"
short_yield = "US3M.GBOND"
[limits]
name = 0.03
sector = 0.25
gross = 0.98
adv = 0.05
band = 0.0025
drawdown_half = 0.05
drawdown_flat = 0.10
[costs]
bps = 10
thin_bps = 20
buy_tax = 0.0
buy_tax_top = 0
borrow = 0.005
[gates]
coverage = 0.98
max_jump = 0.40
'''


def sessions(end: dt.date | None = None) -> list[str]:
    """DAYS weekdays; by default a fixed span, so the demonstration is the same for everybody."""
    day, out = end or dt.date(2026, 12, 4), []
    while len(out) < DAYS:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day -= dt.timedelta(days=1)
    return out[::-1]


def code(i: int) -> str:
    return f"W{i:03d}"


def build(folder: Path, days: list[str] | None = None, *, shocks: bool = False) -> list[str]:
    """Keep the original floor demo stable. The research demo adds repeatable common and stock shocks."""
    lake, days = Lake(folder / "lake.sqlite"), days or sessions()
    rng = random.Random(1729)
    common = [rng.gauss(0, .008) for _ in days] if shocks else []
    lake.replace_listing([(code(i), f"Invented company {i}", f"US{i:010d}") for i in range(SHARES)], days[0])

    def histories():
        for i in range(SHARES):
            drift, price, rows = (i - SHARES / 2) * 0.00002, 50.0 + i, []
            for k, date in enumerate(days):
                factor = 1 + drift + 0.004 * math.sin(k / 7 + i)
                if shocks:
                    factor += common[k] + rng.gauss(0, .006 + .002 * (i % 7))
                price *= factor
                rows.append((date, round(price * 0.999, 4), round(price * 1.01, 4), round(price * 0.99, 4),
                             round(price, 4), 1_000_000.0, None))
            yield code(i), rows, {}, {}
        index = [(d, 400 + k * 0.2, 401 + k * 0.2, 399 + k * 0.2, 400.5 + k * 0.2, 5e7, None) for k, d in enumerate(days)]
        if shocks:
            price, index = 400., []
            for d, shock in zip(days, common):
                price *= 1.0004 + shock
                index.append((d, price, price * 1.01, price * .99, price, 5e7, None))
        yield "SPY", index, {}, {}

    lake.add_histories(histories())
    lake.add_series("US10Y.GBOND", [(d, 4.5) for d in days])
    lake.add_series("US3M.GBOND", [(d, 4.0) for d in days])
    lake.add_sectors({code(i): f"Sector {i % 8}" for i in range(SHARES)})
    lake.close()
    return days
