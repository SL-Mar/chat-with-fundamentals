"""Seed an empty lake from an existing eodhd-lean-lake raw cache, so only the missing sessions are fetched.

The cache holds each share's whole history as fetched earlier. It is not a point-in-time record of
what the vendor said on each day, so the journal marks the seeded span as such.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator

from eodhd_lean_lake.client import MissingKey
from eodhd_lean_lake.events import parse_split
from eodhd_lean_lake.store import RawStore

from . import gates
from .config import Fund
from .lake import Lake
from .steward import _number


THIN_SESSION = 0.2  # a date with under a fifth of the usual number of bars is a closed market


class SeedError(ValueError):
    pass


def _dated(records: Any, start: str, end: str) -> Iterator[dict]:
    for record in records if isinstance(records, list) else []:
        if isinstance(record, dict) and isinstance(record.get("date"), str) and start <= record["date"] <= end:
            yield record


def _history(store: RawStore, exchange: str, code: str, kind: str) -> Any:
    try:
        return store.history(code, exchange, kind)
    except (MissingKey, OSError, ValueError):
        return None  # not in the cache, or unreadable: the share starts with its first fetched session


def seed(fund: Fund, lake: Lake, source: Path, start: str, end: str) -> dict:
    """Load cached histories between start and end. Returns the body of the data.seeded message."""
    if lake.has_bars():
        raise SeedError("seed only an empty lake")
    store, exchange = RawStore(source, None), fund.market.exchange
    counts = {"shares": 0, "bars": 0, "rejected": 0}
    sessions: set[str] = set()

    def batches() -> Iterator[tuple]:
        for code in sorted(lake.listing()):
            eod = _history(store, exchange, code, "eod")
            if not eod:
                continue
            splits = {r["date"]: pair[0] / pair[1] for r in _dated(_history(store, exchange, code, "splits"), start, end)
                      if (pair := parse_split(r.get("split")))}
            dividends = {r["date"]: amount for r in _dated(_history(store, exchange, code, "div"), start, end)
                         if (amount := _number(r.get("unadjustedValue") or r.get("value"))) and amount > 0}
            rows, previous = [], None
            for record in sorted(_dated(eod, "", end), key=lambda r: r["date"]):
                values = [_number(record.get(k)) for k in ("open", "high", "low", "close", "volume")]
                if None in values or not gates.sound(*values):
                    counts["rejected"] += record["date"] >= start
                    continue
                date = record["date"]
                if date >= start:
                    why = gates.flag(values[3], values[4], previous, splits.get(date), date in dividends,
                                     fund.gates.max_jump)
                    rows.append((date, *values, why))
                previous = values[3]
            if rows:
                counts["shares"] += 1
                counts["bars"] += len(rows)
                sessions.update(r[0] for r in rows)
                yield code, rows, splits, dividends

    lake.add_histories(batches())
    closed = lake.drop_thin_sessions(THIN_SESSION)
    return {"start": start, "end": end, "sessions": len(sessions) - len(closed), "closed_days_dropped": closed, **counts}
