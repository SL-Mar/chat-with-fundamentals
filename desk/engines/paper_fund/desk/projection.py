"""Enforce exposure on reachable holdings at decision closes. No forecasts of opening prices."""
from __future__ import annotations

from collections import defaultdict
from math import ceil, floor

from .. import market
from ..config import Fund
from ..lake import Lake
from ..reference import UNKNOWN
from ..pods.allocation import CONTROL as ALLOCATION_ARMS
from .book import to_orders


def project(fund: Fund, lake: Lake, date: str, weights: dict, held: dict, bars: dict,
            nav: float, blocked: list, sectors: dict, limits: list) -> tuple[dict, dict]:
    """Sell first, reserve space for residual holdings, then limit purchases and resize the hedge."""
    hedge = fund.benchmark
    tradable = {c for c, b in bars.items() if b.flag is None} - fund.restricted
    prices = {c: b.close for c, b in bars.items()}
    for c in held.keys() - prices.keys():
        last = market.last_close(lake, c, date)
        if last is None:
            raise ValueError(f"cannot project unpriced holding {c}")
        prices[c] = last[1]
    volumes = market.average_volume(lake, date)
    cap = {c: int(fund.limits.adv * volumes.get(c, 0)) for c in tradable}
    orders = to_orders(weights, held, prices, nav, fund.limits.band, tradable, blocked)

    if fund.mandate_names:
        # Small mandate trades and exits still face the same liquidity and aggregate caps below.
        orders.update({c: n for c, n in to_orders(weights, held, prices, nav, 0, tradable, blocked).items()
                       if c in fund.mandate_names})
    if fund.allocation or fund.experiment in ALLOCATION_ARMS:
        # Keep small new positions and risk reductions executable. Liquidity caps still apply below.
        for code, n in to_orders(weights, held, prices, nav, 0, tradable, blocked).items():
            if code not in held or (n < 0 and any(x["limit"] == "drawdown" for x in limits)):
                orders[code] = n

    def cut(label, code, before, action):
        limits.append({"limit": label, "code": code, "value": before, "action": action})

    # A drift band must never prevent an otherwise feasible reduction through a hard name cap.
    for c, n in held.items():
        if c != hedge and c in tradable and n * prices[c] > nav * fund.limits.name:
            orders[c] = min(orders.get(c, 0), int(nav * fund.limits.name / prices[c]) - round(n))
    for c, n in sorted(orders.items()):
        if abs(n) > cap[c]:
            cut("order size", c, abs(n), f"cut to {cap[c]}")
            orders[c] = cap[c] if n > 0 else -cap[c]

    longs = sorted((held.keys() | orders.keys()) - {hedge})
    buys = {c: max(orders.get(c, 0), 0) for c in longs}
    residual = {c: held.get(c, 0) + min(0, orders.get(c, 0)) for c in longs}

    def value(qty, names):
        return sum(qty[c] * prices[c] for c in names)

    def fit(names, budget, label, key):
        base, requested = value(residual, names), value(buys, names)
        if base > budget + 1e-6:
            cut("residual " + label, key, base / nav, "existing positions exceed budget")
        room = max(0, budget - base)
        if requested > room + 1e-6:
            for c in names:
                buys[c] = floor(buys[c] * room / requested)
            cut(label, key, requested / nav, "reduced additions after execution limits")

    groups = defaultdict(list)
    for c in longs:
        groups[sectors.get(c, UNKNOWN)].append(c)
        buys[c] = min(buys[c], max(0, int(nav * fund.limits.name / prices[c]) - round(residual[c])))
    for sector, codes in sorted(groups.items()):
        if sector == UNKNOWN:
            for c in codes:
                if buys[c] or residual[c]:
                    cut("unknown sector", c, buys[c], "no addition")
                    buys[c] = 0
        fit(codes, nav * fund.limits.sector, "sector", sector)

    target_long = sum(w for w in weights.values() if w > 0)
    target_short = -weights.get(hedge, 0)
    target_net = max(0, target_long - target_short)
    price, current = prices.get(hedge, 0), -round(held.get(hedge, 0))
    room = cap.get(hedge, 0)
    # A short is insurance on real longs. If it cannot be opened, use cash to cap net exposure.
    max_short = min(target_short * nav, (current + room) * price)
    gross_budget = min(fund.limits.gross, target_long) * nav
    fit(longs, min(gross_budget, target_net * nav + max_short), "exposure", "long")
    for c in longs:
        if orders.get(c, 0) > 0:
            orders[c] = buys[c]
    long_value = value(residual, longs) + value(buys, longs)
    if price:
        desired = target_short / target_long * min(long_value, target_long * nav) if target_long else 0
        required = ceil((long_value - target_net * nav) / price) if target_short else 0
        desired_units = min(floor(long_value / price), max(required, floor(desired / price)))
        short = min(current + room, max(current - room, desired_units))
        # Retain the drift band only where it cannot create an uncovered short or excess net exposure.
        if (target_short and 0 <= current * price <= long_value
                and long_value - current * price <= target_net * nav
                and abs(short - current) * price <= fund.limits.band * nav):
            short = current
        orders[hedge] = current - short

    orders = {c: n for c, n in sorted(orders.items()) if n}
    projected = {c: (held.get(c, 0) + orders.get(c, 0)) * prices[c] / nav
                 for c in sorted(held.keys() | orders.keys()) if held.get(c, 0) + orders.get(c, 0)}
    net = sum(projected.values())
    if net < -1e-9 or net > target_net + 1e-9:
        cut("residual net", hedge, net, "outside target after liquidity and whole shares")
    for c, w in projected.items():
        if w > fund.limits.name + 1e-9 and c != hedge:
            cut("residual name", c, w, "position cannot be reduced fully")
    if not weights and projected:
        cut("liquidation pending", hedge, len(projected), "continue exits until confirmed flat")
    return orders, projected
