"""Data steward: nightly EODHD intake, unchanged snapshots, gates, price lake. Never guesses a gap."""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from pathlib import Path
from typing import Any

from eodhd_lean_lake.build import Market
from eodhd_lean_lake.client import Client, MissingKey
from eodhd_lean_lake.events import parse_split

from . import gates, market, snapshot
from .config import Fund
from .lake import Lake

LISTING_DAYS = 30
ACTIONS = {"splits": "split", "dividends": "dividend"}
# EODHD files some warrants, units and rights as Common Stock (same rule as eodhd-lean-lake).
US_NOT_SHARES = re.compile(r"-(WT|WS|U|UN|R|RT)$")
NAME_NOT_SHARES = re.compile(r"\b(WTS?|WARRANTS?|RIGHTS?)\b", re.I)


class GateStop(RuntimeError):
    """The night's data cannot be used: the cycle is skipped and positions are held."""


def _rows(payload: Any) -> list[dict]:
    return [r for r in payload if isinstance(r, dict) and isinstance(r.get("code", r.get("Code")), str)] \
        if isinstance(payload, list) else []


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def is_share(market: Market, row: dict) -> bool:
    code, name = row["Code"], row.get("Name") or ""
    if row.get("Type") != "Common Stock" or (market.venues and row.get("Exchange") not in market.venues):
        return False
    if market.key == "us" and (US_NOT_SHARES.search(code) or (
            row.get("Exchange") == "NASDAQ" and len(code) == 5 and code[4] in "WRU")):
        return False
    return not NAME_NOT_SHARES.search(name)


def _get(client: Client | None, path: str, **params: Any) -> Any:
    if client is None:
        raise MissingKey()
    return client.get(path, **params)


def refresh_listing(fund: Fund, lake: Lake, raw: Path, client: Client | None, date: str) -> list[str]:
    """Monthly: the exchange's shares, still listed or gone. Returns codes now held by another company."""
    last = lake.listing_date()
    if last and (dt.date.fromisoformat(date) - dt.date.fromisoformat(last)).days < LISTING_DAYS:
        return []
    path, shares = f"exchange-symbol-list/{fund.market.exchange}", {}
    for name, params in (("listing-delisted", {"delisted": 1}), ("listing", {})):  # a listed company wins a reused code
        payload, _ = snapshot.take(raw, date, name, lambda p=params: _get(client, path, **p),
                                   keep=lambda rows, n=name: bool(rows) or n != "listing")
        for row in _rows(payload):
            if is_share(fund.market, row):
                shares[row["Code"]] = (row["Code"], str(row.get("Name") or ""), str(row.get("Isin") or ""))
    if not shares:
        raise GateStop("empty listing")
    return lake.replace_listing(shares.values(), date)


def _actions(payload: Any, kind: str, date: str, followed: dict) -> dict[str, float]:
    out = {}
    for row in _rows(payload):
        if row.get("date") != date or row["code"] not in followed:
            continue
        if kind == "split":
            pair = parse_split(row.get("split"))
            value = pair[0] / pair[1] if pair else None
        else:
            value = _number(row.get("dividend"))
        if value is not None and value > 0:
            out[row["code"]] = value
    return out


def _session(payload: Any, date: str, followed: dict) -> list[dict]:
    return [r for r in _rows(payload) if r.get("date") == date and r["code"] in followed]


def intake(fund: Fund, lake: Lake, raw: Path, client: Client | None, date: str, backfill: bool) -> dict:
    """Fetch (or re-read) one session, gate it, store it. Returns the body of the data.event message."""
    changed = set(refresh_listing(fund, lake, raw, client, date))
    followed, previous = lake.listing(), lake.previous(date)
    followed.setdefault(fund.benchmark, "")  # the index fund is followed too; it never enters the universe
    traded = sum(value for _, value in previous.values())
    bulk = f"eod-bulk-last-day/{fund.market.exchange}"

    def coverage(codes: set[str]) -> float:
        """Share of the last session's value traded whose shares have a bar today. Weighted by value
        because a thinly traded share has no bar on a day without a trade: that is not a missing file."""
        return sum(previous[c][1] for c in codes & previous.keys()) / traded if traded else 1.0

    def prices(row):
        return [_number(row.get(k)) for k in ("open", "high", "low", "close", "volume")]

    def verdict(payload: Any) -> str | None:
        rows = _session(payload, date, followed)
        if not rows:
            return "no session"
        codes = {r["code"] for r in rows if None not in (v := prices(r)) and gates.sound(*v)}
        if not codes:
            return "no valid bars"
        if len({r["code"] for r in rows}) != len(rows):
            return "duplicate symbol in daily file"
        return None if coverage(codes) >= fund.gates.coverage else f"coverage {coverage(codes):.3f}"

    # An empty or partial file is not archived: the vendor may not have published the session yet.
    payload, digest = snapshot.take(raw, date, "eod", lambda: _get(client, bulk, date=date),
                                    keep=lambda p: verdict(p) is None)
    if reason := verdict(payload):
        raise GateStop(reason)
    hashes, actions = {"eod": digest}, {}
    for name, kind in ACTIONS.items():
        extra, hashes[name] = snapshot.take(raw, date, name, lambda n=name: _get(client, bulk, date=date, type=n))
        actions[kind] = _actions(extra, kind, date, followed)

    bars, flags, rejected = [], Counter(), []
    for row in _session(payload, date, followed):
        values = prices(row)
        if None in values or not gates.sound(*values):
            rejected.append(row["code"])
            continue
        code, close, volume = row["code"], values[3], values[4]
        why = "identity" if code in changed else gates.flag(
            close, volume, previous.get(code, (None,))[0], actions["split"].get(code), code in actions["dividend"],
            fund.gates.max_jump)
        if why:
            flags[why] += 1
        bars.append((code, *values, why))
    lake.add_day(date, bars, actions["split"], actions["dividend"])
    hashes["normalized"] = lake.day_digest(date)
    prior = lake.db.execute("SELECT max(date) FROM sessions WHERE date<?", (date,)).fetchone()[0]
    series = fund.overlay.short_yield
    rate = market.series_at(lake, series, prior) if prior and series else None
    return {"date": date, "overnight": [prior, series, rate], "snapshots": hashes, "bars": len(bars), "flagged": dict(sorted(flags.items())),
            "rejected": len(rejected), "rejected_codes": sorted(rejected), "splits": len(actions["split"]), "dividends": len(actions["dividend"]),
            "coverage": round(coverage({b[0] for b in bars}), 4),
            "identity_changes": sorted(changed), "backfill": backfill}
