"""Monthly universe: the most traded shares, decided only from sessions before the month starts."""
from __future__ import annotations

import hashlib
import statistics
from collections import defaultdict

from .config import Fund
from .lake import Lake

WINDOW = 126          # sessions looked at
MIN_BARS = 100        # bars a share needs inside the window
DVOL_BARS = 63        # its last bars whose median value traded ranks it


class NotEnoughHistory(RuntimeError):
    pass


def build(fund: Fund, lake: Lake, month: str, *, rules: dict | None = None) -> list[str]:
    """Members of the month, most traded first. Uses no bar dated inside or after the month."""
    cutoff = f"{month}-01"
    window = [d for d, in lake.db.execute(
        "SELECT date FROM sessions WHERE date < ? ORDER BY date DESC LIMIT ?", (cutoff, WINDOW))]
    if len(window) < WINDOW:
        raise NotEnoughHistory(f"universe {month}: {len(window)} sessions stored, {WINDOW} needed")
    listed, last = lake.listing(), window[0]
    history: dict[str, list[tuple[float, float]]] = defaultdict(list)
    bad: set[str] = set()
    for code, date, close, volume, flag in lake.db.execute(
            "SELECT code, date, close, volume, flag FROM bars WHERE date BETWEEN ? AND ? ORDER BY date",
            (window[-1], last)):
        if code not in listed:
            continue
        history[code].append((close, close * volume))
        if flag == "identity" or (date == last and flag is not None):
            bad.add(code)
    final = {code for code, in lake.db.execute("SELECT code FROM bars WHERE date = ?", (last,))}
    minimum, floor, turnover, top = ((rules["bars"], rules["price"], rules["cash"], rules["size"])
                                     if rules else (MIN_BARS, fund.universe.min_price, 0, fund.universe.top))
    ranked = []
    for code, rows in history.items():
        if code in bad or code not in final or len(rows) < minimum or rows[-1][0] < floor:
            continue
        median = statistics.median(v for _, v in rows[-DVOL_BARS:])
        if median >= turnover and (not rules or median > 0):
            ranked.append((median, code))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [code for _, code in ranked[:top]]


def ensure(fund: Fund, lake: Lake, date: str) -> dict | None:
    """Decide the universe of the date's month if it is not decided yet. Returns the message body."""
    month = date[:7]
    if lake.universe(month):
        return None
    codes = build(fund, lake, month)
    if not codes:
        raise NotEnoughHistory(f"universe {month}: no share qualifies")
    lake.set_universe(month, codes)
    return {"month": month, "members": len(codes), "sha256": hashlib.sha256(",".join(codes).encode()).hexdigest()}
