"""Portfolio manager: blends the pods into one book under the budgets. Numbers only: no model writes here."""
from __future__ import annotations

from ..config import Fund
from ..market import Bar
from .book import to_orders


def propose(fund: Fund, pods: dict[str, dict[str, float]], scale: float, positions: dict[str, float],
            bars: dict[str, Bar], nav: float, flagged: set[str], mix=None) -> dict:
    """Body of the pm.book message: fund weights (the hedge is a negative weight), orders, and a memo."""
    budgets = {"momentum": fund.pods.momentum, "earnings_drift": fund.pods.earnings_drift}
    if "low_beta" in pods:
        budgets["low_beta"] = fund.pods.low_beta
    if mix:
        budgets["momentum"] = max(0., budgets["momentum"] - mix["allocated"] / fund.limits.gross)
    weights: dict[str, float] = {}
    source: dict[str, list[str]] = {}
    for pod, targets in sorted(pods.items()):
        for code, weight in targets.items():
            if code in fund.restricted or code == fund.benchmark:
                continue
            weights[code] = weights.get(code, 0.0) + budgets[pod] * weight * fund.limits.gross
            source.setdefault(code, []).append(pod)
    for key, sleeve in (mix or {}).get("sleeves", {}).items():
        for code, weight in sleeve["targets"].items():
            if code in fund.restricted or code == fund.benchmark:
                raise ValueError("Ineligible mandate instrument")
            weights[code] = weights.get(code, 0.) + weight
            source.setdefault(code, []).append("mandate " + key[:8])
    long = sum(weights.values())
    if scale < 1 and long:
        weights[fund.benchmark] = -(1 - scale) * long
    weights = {code: round(w, 6) for code, w in sorted(weights.items())}
    tradable = {code for code, bar in bars.items() if bar.flag is None}
    prices = {code: bar.close for code, bar in bars.items()}
    orders = to_orders(weights, positions, prices, nav, fund.limits.band, tradable, flagged)
    largest = sorted(orders, key=lambda c: -abs(orders[c]) * prices[c])[:10]
    lines = [f"{'Buy' if orders[c] > 0 else 'Sell'} {abs(orders[c])} {c} "
             f"({', '.join(source.get(c, ['hedge' if c == fund.benchmark else 'exit']))})" for c in largest]
    memo = (f"{len(weights) - (fund.benchmark in weights)} names, long book {long:.1%} of the fund, exposure scale "
            f"{scale:.1f}, {len(orders)} orders. Largest: " + "; ".join(lines) + ".") if orders else \
           f"{len(weights) - (fund.benchmark in weights)} names, long book {long:.1%}, no order today."
    return {"weights": weights, "orders": orders, "memo": memo, "config": fund.digest,
            "blocked": sorted(flagged & weights.keys())}
