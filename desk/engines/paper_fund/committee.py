"""Prepare a private research floor with a matched reference portfolio and dated market inputs."""
from __future__ import annotations

import datetime as dt
import json
import math
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from . import cycle, feedback, floor, market, sessions, universe
from .config import Fund
from .desk.compliance import digest
from .journal import Journal
from .lake import Lake

WARM = 61


def dates(lake: Lake, fund: Fund, start: str, end: str, *, synthetic: bool) -> list[str]:
    days = [d for d, in lake.db.execute(
        "SELECT date FROM sessions WHERE date BETWEEN ? AND ? ORDER BY date", (start, end))]
    if not 60 <= len(days) <= 756 or days[0] != start or days[-1] != end:
        raise ValueError("Choose 60 to 756 stored sessions including both endpoints")
    if not synthetic and (not sessions.trading(fund.market.key, dt.date.fromisoformat(start))
                          or any(sessions.following(fund.market.key, a) != b for a, b in zip(days, days[1:]))):
        raise ValueError("Incomplete trading calendar for the committee window")
    return days


def snapshot(fund: Fund, lake: Lake, entries: list[dict], *, synthetic: bool = False) -> dict:
    """Fixed monthly ranks and raw bars. Never derive selection from final membership."""
    nav = {m["cycle"]: m["body"]["exact"][0] for m in entries if m["kind"] == "acct.nav"}
    if not nav or any(m["kind"] == "cycle.stopped" for m in entries):
        raise ValueError("Incomplete reference replay")
    days = dates(lake, fund, min(nav), max(nav), synthetic=synthetic)
    seals = [m for m in entries if m["kind"] == "orders.frozen"]
    if (len(nav) != sum(m["kind"] == "acct.nav" for m in entries) or days != list(nav) or [m["cycle"] for m in seals] != days
            or any(m["body"]["mode"] != "simulated" or m["body"]["policy"]["config"] != fund.digest for m in seals)
            or not all(math.isfinite(v) and v > 0 for v in nav.values())):
        raise ValueError("Reference portfolio and simulation inputs differ")
    warm = market.sessions(lake, days[0], WARM + 1)[:-1]
    if len(warm) != WARM:
        raise ValueError("Missing signal history")
    if not synthetic and any(sessions.following(fund.market.key, a) != b
                             for a, b in zip(warm, warm[1:] + days[:1])):
        raise ValueError("Incomplete trading calendar in signal history")
    window = warm + days
    index = market.proxy_curve(lake, fund.benchmark, window)
    if len(index) != len(window):
        raise ValueError("Incomplete benchmark total returns")
    ranks = {month: lake.universe(month) for month in sorted({d[:7] for d in days})}
    if not all(ranks.values()):
        raise ValueError("Missing monthly stock list")
    names = sorted(set().union(*ranks.values()) - fund.restricted - {fund.benchmark})
    if not names or len(names) * len(window) > 1_500_000:
        raise ValueError("Choose a smaller non-empty research universe or period")
    instruments = instruments_for(lake, names, window)
    payload = dict(dates=window, first=WARM, market=fund.market.key, synthetic=synthetic,
                   reference="Fixed low beta and momentum" if fund.allocation == "fixed" else "Fund rules",
                   nav=list(nav.values()), index=list(index.values()), benchmark=fund.benchmark,
                   members=ranks, assets=instruments, capital=fund.capital, currency=fund.market.currency,
                   top=fund.universe.top, minimum=fund.universe.min_price, limits=dict(fund.limits.values),
                   costs=dict(fund.costs.values), config=fund.digest, journal=entries[-1]["hash"])
    return dict(payload, id=digest(payload))


def prepare(fund: Fund, state: Path, start: str, end: str, out: Path, reference: str) -> Path:
    """Run the existing desks in a new directory without vendor or model calls."""
    source = state / "lake.sqlite"
    if not source.is_file() or out.exists():
        raise ValueError("Use a prepared --state directory and a fresh --out directory")
    if reference not in ("fund", "fixed"):
        raise ValueError("Unknown reference portfolio")
    fund = replace(fund, allocation="fixed" if reference == "fixed" else "")
    out.mkdir(mode=0o700, parents=True)
    local = out / "lake.sqlite"
    try:
        feedback.snapshot(source, local, fund, None, start, end)
        with closing(Lake(local)) as lake:
            days = dates(lake, fund, start, end, synthetic=False)
            for month in sorted({d[:7] for d in days}):
                lake.set_universe(month, universe.build(fund, lake, month))
        result = cycle.simulate(fund, out, start, end, "reference")
        if not result or any(m["kind"] != "orders.frozen" for m in result):
            raise ValueError("Reference replay stopped. Inspect the reference journal before appraisal.")
        journal = Journal(out / "reference" / "journal.jsonl")
        journal.verify()
        entries = journal.entries()
        with closing(Lake(local)) as lake:
            packet = snapshot(fund, lake, entries)
            index = market.proxy_curve(lake, fund.benchmark, days)
        path = out / "committee.html"
        path.write_text(floor.render(fund, entries, "simulated", index, committee=packet))
        (out / "manifest.json").write_text(json.dumps({k: packet[k] for k in (
            "id", "market", "reference", "config", "journal", "benchmark")} | {"start": start, "end": end}, indent=2))
        return path
    except (sqlite3.Error, universe.NotEnoughHistory) as exc:
        raise ValueError(f"Cannot prepare committee data: {exc}") from exc


def instruments_for(lake: Lake, names: list[str], window: list[str]) -> list[dict]:
    sectors = dict(lake.db.execute("SELECT code,sector FROM sector"))
    instruments = []
    for code in names:
        params = (code, window[0], window[-1])
        bars = {d: [o, h, c, v, flag or "", 1, 0] for d, o, h, c, v, flag in lake.db.execute(
            "SELECT date,open,high,close,volume,flag FROM bars WHERE code=? AND date BETWEEN ? AND ?", params)}
        for sql, slot in (("SELECT date,ratio FROM splits", 5), ("SELECT date,amount FROM dividends", 6)):
            for day, value in lake.db.execute(sql + " WHERE code=? AND date BETWEEN ? AND ?", params):
                if day not in bars or (slot == 5 and value <= 0):
                    raise ValueError(f"Unmatched corporate action for {code} on {day}")
                bars[day][slot] = value
        instruments.append(dict(code=code, sector=sectors.get(code) or "Unknown",
                                bars=[bars.get(d) for d in window]))
    return instruments
