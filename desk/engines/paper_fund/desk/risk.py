"""Risk manager: checks every proposed book against the limits. Passes, cuts or refuses; never adds risk."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from .. import market
from ..config import Fund
from ..lake import Lake
from ..market import Bar
from ..reference import UNKNOWN
from .projection import project

BLACKOUT_DAYS = 4     # calendar days ahead: about two sessions
VAR_SESSIONS = 250    # sessions of history behind the value at risk
VAR_MINIMUM = 60      # fewer than this: no figure rather than a weak one
RECOVERY = 20         # sessions: a new high over this span lifts the half brake


def brake(fund: Fund, navs: list[tuple[str, float]], previous: str, since: str) -> tuple[str, float]:
    """Brake state (none, half, flat) and the drawdown from the peak since the last release."""
    values = [v for d, v in navs if d >= since] or [navs[-1][1]]
    drawdown = values[-1] / max(values) - 1
    def reached(limit):
        # The published ledger has cent precision. Compare amounts, avoiding division at a boundary.
        current, peak = (Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                         for v in (values[-1], max(values)))
        return current <= peak * (1 - Decimal(str(limit)))

    if previous == "flat" or reached(fund.limits.drawdown_flat):
        return "flat", drawdown  # only an owner decision releases it
    if previous == "half" and values[-1] < max(values[-RECOVERY:]):
        return "half", drawdown
    return ("half" if reached(fund.limits.drawdown_half) else "none"), drawdown


def value_at_risk(lake: Lake, date: str, weights: dict[str, float]) -> float | None:
    """One-day loss, as a part of the fund, that the book would have exceeded on 5 % of the last sessions."""
    window = market.sessions(lake, date, VAR_SESSIONS + 1)
    if len(window) < VAR_MINIMUM + 1 or not weights:
        return 0.0 if not weights else None
    returns = market.daily_returns(lake, weights, window)
    common = set(window[1:])
    for c in weights:
        common.intersection_update(returns.get(c, {}))
    if len(common) < VAR_MINIMUM:
        return None
    days = sorted(sum(w * returns[c][day] for c, w in weights.items()) for day in common)
    return round(max(0.0, -days[int(0.05 * len(days))]), 4)


def review(fund: Fund, lake: Lake, date: str, book: dict, positions: dict[str, float], bars: dict[str, Bar],
           navs: list[tuple[str, float]], previous: str, since: str) -> dict:
    """Body of the risk.decision message: the verdict, each limit applied, and the book that may trade."""
    nav = navs[-1][1] if navs else 0.0
    if nav <= 0 or book.get("config") != fund.digest:
        return {"verdict": "refuse", "brake": previous, "drawdown": 0.0, "weights": {}, "orders": {}, "var": None, "projected": {},
                "limits": [{"limit": "evaluation", "action": "fund value or configuration cannot be checked"}]}
    state, drawdown = brake(fund, navs, previous, since)
    factor = {"none": 1.0, "half": 0.5, "flat": 0.0}[state]
    prices = {code: bar.close for code, bar in bars.items()}
    long = {c: w * factor for c, w in book["weights"].items() if w > 0}
    hedge_ratio = -book["weights"].get(fund.benchmark, 0.0) / sum(w for w in book["weights"].values() if w > 0) \
        if long else 0.0
    applied = [{"limit": "drawdown", "value": round(drawdown, 4), "action": f"brake {state}"}] if factor < 1 else []

    soon = {code for code, in lake.db.execute(
        "SELECT DISTINCT code FROM earnings WHERE report_date > ? AND report_date <= date(?, ?)",
        (date, date, f"+{BLACKOUT_DAYS} days"))}
    for code in sorted(soon & long.keys()):
        now = positions.get(code, 0.0) * prices.get(code, 0.0) / nav
        if long[code] > now:
            long[code] = now
            applied.append({"limit": "earnings blackout", "code": code, "action": "no addition"})
    for code in sorted(long):
        if long[code] > fund.limits.name:
            applied.append({"limit": "single name", "code": code, "value": round(long[code], 4), "action": "cut"})
            long[code] = fund.limits.name
    sectors, totals = lake.sectors(), {}
    for code, weight in long.items():
        totals[sectors.get(code, UNKNOWN)] = totals.get(sectors.get(code, UNKNOWN), 0.0) + weight
    for sector, total in sorted(totals.items()):
        if total > fund.limits.sector:
            applied.append({"limit": "sector", "code": sector, "value": round(total, 4), "action": "scaled down"})
            for code in long:
                if sectors.get(code, UNKNOWN) == sector:
                    long[code] *= fund.limits.sector / total
    gross = sum(long.values())
    if gross > fund.limits.gross + 1e-9:
        applied.append({"limit": "long book", "value": round(gross, 4), "action": "scaled down"})
        long = {c: w * fund.limits.gross / gross for c, w in long.items()}
    weights = {c: round(w, 6) for c, w in sorted(long.items()) if w > 0}
    if hedge_ratio and weights:
        weights[fund.benchmark] = round(-hedge_ratio * sum(weights.values()), 6)

    try:
        orders, projected = project(fund, lake, date, weights, positions, bars, nav, book["blocked"], sectors, applied)
    except ValueError as exc:
        return {"verdict": "refuse", "brake": state, "drawdown": drawdown, "weights": weights, "projected": {},
                "orders": {}, "var": None, "limits": [{"limit": "evaluation", "action": str(exc)}]}
    verdict = "pass" if not applied and orders == book["orders"] and weights == book["weights"] else "cut"
    return {"verdict": verdict, "brake": state, "drawdown": round(drawdown, 6), "limits": applied,
            "weights": weights, "projected": projected, "orders": orders,
            "var": value_at_risk(lake, date, projected)}
