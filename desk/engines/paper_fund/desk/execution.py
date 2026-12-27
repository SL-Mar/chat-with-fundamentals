"""Execution trader: simulated fills at the next open. Chooses nothing: it fills the frozen list or leaves it."""
from __future__ import annotations

from math import isfinite
from typing import NamedTuple

from ..config import Fund
from ..market import Bar


class Fill(NamedTuple):
    code: str
    shares: int
    price: float
    cost: float
    tax: float


def fill(fund: Fund, code: str, shares: int, bar: Bar | None, split: float | None, rank: int | None) -> Fill | None:
    """An opening print survives a later close-based jump flag.

    A zero-volume record has no trade. A reassigned symbol has no matching security.
    Split discrepancies are handled by settlement, never by selectively canceling fills.
    """
    if bar is None or not isfinite(bar.open) or bar.open <= 0 or bar.volume <= 0 or bar.flag == "identity":
        return None
    if split:  # the order was sized before the split took effect
        shares = round(shares * split)
    if not shares:
        return None
    notional = abs(shares) * bar.open
    thin = rank is None or rank > fund.universe.top / 2
    cost = notional * (fund.costs.thin_bps if thin else fund.costs.bps) / 10_000
    taxed = shares > 0 and rank is not None and rank <= fund.costs.buy_tax_top
    return Fill(code, shares, bar.open, cost, notional * fund.costs.buy_tax if taxed else 0.0)
