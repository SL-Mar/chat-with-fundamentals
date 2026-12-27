"""From target weights to whole-share orders. One rule, used by the portfolio manager and by risk."""
from __future__ import annotations

from typing import Collection


def to_orders(weights: dict[str, float], positions: dict[str, float], prices: dict[str, float], nav: float,
              band: float, tradable: Collection[str], no_buy: Collection[str] = ()) -> dict[str, int]:
    """Signed share orders that move the positions to the weights.

    No order for a share that cannot be traded today, for a purchase that is blocked, or for a
    difference inside the band (unless the share has left the book: an exit is always complete)."""
    orders = {}
    for code in sorted(weights.keys() | positions.keys()):
        price, weight = prices.get(code), weights.get(code, 0.0)
        if code not in tradable or not price:
            continue
        delta = int(weight * nav / price) - round(positions.get(code, 0.0))
        if not delta or (weight and abs(delta) * price <= band * nav):
            continue
        if delta > 0 and code in no_buy:
            continue
        orders[code] = delta
    return orders
