"""Earnings drift pod: buy after a large positive earnings surprise confirmed by the price, hold 40 sessions."""
from __future__ import annotations

from .. import market
from ..config import Fund
from ..lake import Lake

SURPRISE = 0.10       # actual above estimate, as a part of the estimate's size
REACTION = 0.02       # share above the index fund on the first session after the release
HOLD = 40             # sessions
SLOTS = 40            # names at most, each 1/SLOTS of the pod


def _released(lake: Lake, before: str, date: str) -> list[tuple[str, float, float]]:
    """Releases whose first trading reaction is the session `date`: before the open that day, or after
    the previous close."""
    rows = lake.db.execute(
        "SELECT code, actual, estimate FROM earnings WHERE actual IS NOT NULL AND estimate IS NOT NULL AND ("
        "(timing = 'BeforeMarket' AND report_date > ? AND report_date <= ?) OR "
        "(timing != 'BeforeMarket' AND report_date >= ? AND report_date < ?))", (before, date, before, date))
    return rows.fetchall()


def targets(fund: Fund, lake: Lake, date: str, previous: dict | None) -> dict:
    """Body of the pod.targets message: positions carried, expired and opened today."""
    window = market.sessions(lake, date, HOLD + 1)
    entries = {code: entered for code, entered in (previous or {"detail": {"entries": {}}})["detail"]["entries"].items()
               if entered > window[0] or len(window) <= HOLD}  # entered fewer than HOLD sessions ago
    opened = []
    if len(window) >= 2:
        members, today, pair = lake.universe(date[:7]), market.day(lake, date), window[-2:]
        moves = market.total_returns(lake, set(members) | {fund.benchmark}, pair)
        index = moves.get(fund.benchmark)
        for code, actual, estimate in sorted(_released(lake, pair[0], date)):
            if len(entries) >= SLOTS or code in entries or code not in members or index is None or not estimate:
                continue
            beat = (actual - estimate) / abs(estimate)
            if (beat > SURPRISE and moves.get(code, -1.0) - index > REACTION
                    and code in today and today[code].close >= fund.universe.min_price):
                entries[code] = date
                opened.append([code, round(beat, 4), round(moves[code] - index, 4)])
    return {"pod": "earnings_drift", "targets": {c: round(1 / SLOTS, 6) for c in sorted(entries)},
            "detail": {"entries": dict(sorted(entries.items())), "opened": opened}}
