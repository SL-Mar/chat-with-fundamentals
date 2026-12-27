"""Data gates of the steward: what makes a bar unusable, and what makes it "held, not traded"."""
from __future__ import annotations

import math

from eodhd_lean_lake.events import SENTINEL_PRICE


def sound(open_: float, high: float, low: float, close: float, volume: float) -> bool:
    """A bar that can be stored at all: positive finite prices in a consistent range, no placeholder."""
    prices = (open_, high, low, close)
    if not all(math.isfinite(x) for x in (*prices, volume)) or min(prices) <= 0 or volume < 0:
        return False
    return max(prices) < SENTINEL_PRICE and low <= min(open_, close) and high >= max(open_, close)


def flag(close: float, volume: float, previous: float | None, split: float | None, dividend: bool,
         max_jump: float) -> str | None:
    """Why a stored bar must not be traded on today, or None. The position is kept either way."""
    if volume <= 0:
        return "no-volume"
    if previous is None:
        return None
    move = close / previous
    if split is not None:  # `split` new shares for one old: the price should divide by it
        return "split-mismatch" if abs(math.log(move * split)) > math.log1p(max_jump) else None
    if abs(move - 1) > max_jump and not dividend:
        return "jump"
    return None
