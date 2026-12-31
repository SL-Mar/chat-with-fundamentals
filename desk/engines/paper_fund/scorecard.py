"""Compare continuous paper NAV with dated, local-currency index returns. No vendor calls."""
from __future__ import annotations

import argparse
import calendar
import csv
import datetime as dt
import json
import math
from pathlib import Path

from . import sessions
from .journal import Journal

SERIES = {"us": ("USD", "SPX", "SPTR"), "fr": ("EUR", "PX1", "PX1GR")}
FIELDS = ["series", "currency", "start", "end", "return_pct", "source"]


def references(path: Path) -> dict:
    """Input is a reviewed table of percentages, never an ETF substitution."""
    allowed = {symbol: currency for currency, price, total in SERIES.values() for symbol in (price, total)}
    out = {}
    with path.open(newline="") as src:
        reader = csv.DictReader(src)
        if reader.fieldnames != FIELDS:
            raise ValueError(f"expected columns {FIELDS}")
        for row in reader:
            name, start, end = row["series"], row["start"], row["end"]
            if name not in allowed or allowed[name] != row["currency"]:
                raise ValueError("unrecognized index or currency")
            key = name, start, end
            value = float(row["return_pct"])
            if (None in row or not math.isfinite(value) or value < -100 or key in out
                    or not (row["source"] or "").strip() or dt.date.fromisoformat(start) >= dt.date.fromisoformat(end)):
                raise ValueError(f"invalid or duplicate observation {key}")
            out[key] = {"return_pct": value, "source": row["source"]}
    return out


def _close(market: str, day: dt.date) -> str:
    while day != dt.date(2025, 12, 31) and not sessions.trading(market, day):
        day -= dt.timedelta(days=1)
    return day.isoformat()


def boundaries(market: str, end: str) -> dict[str, str]:
    day = dt.date.fromisoformat(end)
    if not sessions.trading(market, day):
        raise ValueError("end must be an exchange session")
    year, m = divmod(day.year * 12 + day.month - 4, 12)
    start = dt.date(year, m + 1, min(day.day, calendar.monthrange(year, m + 1)[1]))
    # Early 2026 lies outside the supported calendar for the trailing window.
    result = {"ytd": _close(market, dt.date(day.year - 1, 12, 31))}
    if start >= dt.date(2025, 12, 31):
        result["three_months"] = _close(market, start)
    return result


def compare(market: str, navs: list[tuple[str, float]], end: str, refs: dict) -> dict:
    """Use only the requested boundaries. A gap invalidates the affected window."""
    currency, price, total = SERIES[market]
    if any(not math.isfinite(v) or v <= 0 for _, v in navs) or any(
            a[0] >= b[0] for a, b in zip(navs, navs[1:])):
        raise ValueError("invalid or unordered NAV")
    windows = {}
    for period, start in boundaries(market, end).items():
        rows = [(d, v) for d, v in navs if start <= d <= end]
        complete = bool(rows and rows[0][0] == start and rows[-1][0] == end and all(
            sessions.following(market, a[0]) == b[0] for a, b in zip(rows, rows[1:])))
        result = 100 * (rows[-1][1] / rows[0][1] - 1) if complete else None
        row = {"start": start, "end": end, "fund_pct": result,
               "sessions": len(rows)-1 if complete else None}
        for name in (price, total):
            observation = refs.get((name, start, end))
            gap = result - observation["return_pct"] if observation and complete else None
            row[name] = {"observation": observation, "gap_pp": gap}
        windows[period] = row
    return {"market": market, "currency": currency, "windows": windows}


def read_book(path: Path, market: str) -> list[tuple[str, float]]:
    journal = Journal(path)
    journal.verify()
    entries = journal.entries()
    seals = [e["body"] for e in entries if e["kind"] == "orders.frozen"]
    if not seals or any(s.get("policy", {}).get("market") != market for s in seals):
        raise ValueError("book has no verified market identity")
    return [(e["cycle"], e["body"]["exact"][0]) for e in entries if e["kind"] == "acct.nav"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", choices=SERIES)
    parser.add_argument("journal", type=Path)
    parser.add_argument("benchmarks", type=Path)
    parser.add_argument("end")
    args = parser.parse_args()
    print(json.dumps(compare(args.market, read_book(args.journal, args.market),
                             args.end, references(args.benchmarks)), indent=2, allow_nan=False))
