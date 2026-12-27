"""Reference data kept by the steward besides the daily bars: index fund history, yields, earnings, sectors."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

from eodhd_lean_lake.client import Client

from . import gates, snapshot
from .config import Fund
from .lake import Lake
from .steward import _get, _number, _rows

BENCHMARK_BARS = 260      # history the trend condition needs
HISTORY_DAYS = 600
UNKNOWN = "Unknown"


def shift(date: str, days: int) -> str:
    return (dt.date.fromisoformat(date) + dt.timedelta(days=days)).isoformat()


def spans(start: str, end: str, days: int) -> list[tuple[str, str]]:
    """Consecutive date ranges of at most `days` days covering start to end."""
    out, first = [], start
    while first <= end:
        last = min(shift(first, days - 1), end)
        out.append((first, last))
        first = shift(last, 1)
    return out


def benchmark(fund: Fund, lake: Lake, raw: Path, client: Client | None, date: str) -> int:
    """Fetch the index fund's history once, when the lake holds too little of it."""
    have = lake.db.execute("SELECT count(*) FROM bars WHERE code = ? AND date <= ?", (fund.benchmark, date)).fetchone()[0]
    if have >= BENCHMARK_BARS:
        return 0
    path = f"eod/{fund.benchmark}.{fund.market.exchange}"
    payload, _ = snapshot.take(raw, date, "benchmark-history", lambda: _get(
        client, path, **{"from": shift(date, -HISTORY_DAYS), "to": date}), keep=bool)
    rows = []
    for record in payload if isinstance(payload, list) else []:
        values = [_number(record.get(k)) for k in ("open", "high", "low", "close", "volume")] if isinstance(record, dict) else [None]
        if None not in values and gates.sound(*values) and isinstance(record.get("date"), str):
            rows.append((record["date"], *values))
    lake.add_benchmark(fund.benchmark, rows)
    return len(rows)


def yields(fund: Fund, lake: Lake, raw: Path, client: Client | None, date: str) -> int:
    """Bring each configured yield series up to the date."""
    added = 0
    for label, name in (("yield-long", fund.overlay.long_yield), ("yield-short", fund.overlay.short_yield)):
        last = lake.series_last_date(name)
        if not name or last >= date:
            continue
        start = shift(last, 1) if last else shift(date, -HISTORY_DAYS)
        payload, _ = snapshot.take(raw, date, label, lambda n=name, s=start: _get(client, f"eod/{n}", **{"from": s, "to": date}))
        rows = [(r["date"], value) for r in (payload if isinstance(payload, list) else [])
                if isinstance(r, dict) and isinstance(r.get("date"), str) and (value := _number(r.get("close"))) is not None]
        lake.add_series(name, rows)
        added += len(rows)
    return added


def earnings(fund: Fund, lake: Lake, raw: Path, client: Client | None, start: str, end: str, label: str) -> int:
    """Releases between two dates for the shares we follow: timing, actual and estimated earnings a share."""
    payload, _ = snapshot.take(raw, end, label, lambda: _get(client, "calendar/earnings", **{"from": start, "to": end}))
    suffix, listed, rows = f".{fund.market.exchange}", lake.listing(), []
    for record in _rows(payload.get("earnings") if isinstance(payload, dict) else None):
        code, report = record["code"], record.get("report_date")
        if not code.endswith(suffix) or code[:-len(suffix)] not in listed or not isinstance(report, str):
            continue
        rows.append((code[:-len(suffix)], report, str(record.get("before_after_market") or ""),
                     _number(record.get("actual")), _number(record.get("estimate"))))
    lake.add_earnings(rows)
    return len(rows)


def sectors(fund: Fund, lake: Lake, raw: Path, client: Client | None, date: str, codes: list[str]) -> int:
    """Sector of each share that has none yet (10 API units a share, asked once)."""
    missing = sorted(set(codes) - lake.sectors().keys())
    if not missing:
        return 0

    def fetch(batch: list[str]) -> dict[str, str]:
        found = {}
        for code in batch:
            try:
                answer: Any = _get(client, f"fundamentals/{code}.{fund.market.exchange}", filter="General::Sector")
            except ValueError as error:
                if not str(error).endswith("HTTP 404"):
                    raise
                answer = None  # no fundamentals for this share
            found[code] = answer if isinstance(answer, str) and answer and len(answer) <= 60 else UNKNOWN
        return found

    for start in range(0, len(missing), 25):
        batch = missing[start:start + 25]
        key = hashlib.sha256(json.dumps([fund.market.exchange, batch]).encode()).hexdigest()
        payload, _ = snapshot.take(raw, date, f"sectors-{key}", lambda codes=batch: fetch(codes))
        if not isinstance(payload, dict) or set(payload) != set(batch):
            raise ValueError("sector snapshot does not match request")
        lake.add_sectors(payload)
    return len(missing)


def nightly(fund: Fund, lake: Lake, raw: Path, client: Client | None, date: str) -> dict:
    """Everything the desks need for the date besides the bars. Returns counts for the journal."""
    counts = {"benchmark": benchmark(fund, lake, raw, client, date), "yields": yields(fund, lake, raw, client, date)}
    if fund.pods.earnings_drift > 0:
        counts["earnings"] = earnings(fund, lake, raw, client, shift(date, -4), shift(date, 7), "earnings")
    counts["sectors"] = sectors(fund, lake, raw, client, date, list(lake.universe(date[:7])))
    return counts
