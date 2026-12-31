"""Offline US research cohorts. Only the monthly files are decision inputs."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sqlite3
import statistics
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import NamedTuple

from eodhd_lean_lake import plausibility as pl
from eodhd_lean_lake import universe as lean

from . import config, gates, universe
from .lake import Lake
from .us_history import sessions

DAYS = list(sessions())
INDEX = {d: i for i, d in enumerate(DAYS)}
ENDS = {d[:7]: d for d in DAYS}
DECISIONS = {m: ENDS[prev] for prev, m in zip(ENDS, list(ENDS)[1:]) if m >= "2015-01"}
MIN_BREADTH = 2000


class Candidate(NamedTuple):
    ticker: str
    first: str
    liquidity: float
    fingerprint: tuple

    @property
    def key(self):
        return hashlib.sha256(f"{self.ticker}@{self.first}".encode()).hexdigest()[:24]


def candidates(ticker, first, dates, prices, volumes, minimum, jump, cutoff):
    """Use a trailing window within a single listing. Do not inspect its eventual status."""
    indices, values, closes = [], [], []
    for d, p, v in zip(dates, prices, volumes, strict=True):
        if d > cutoff:
            break
        if d in INDEX:
            if indices and INDEX[d] <= indices[-1]:
                raise ValueError(f"{ticker} duplicate or unordered bars at {d}")
            indices.append(INDEX[d])
            values.append(p * v)
            closes.append(p)
    if len(indices) < universe.MIN_BARS:
        return
    starts, before = pl.gaps([DAYS[i] for i in indices], values, DAYS, universe.DVOL_BARS)
    for month, asof in DECISIONS.items():
        day = INDEX[asof]
        if day > indices[-1]:
            break
        i = bisect_right(indices, day)
        if i < universe.MIN_BARS or indices[i - 1] != day or indices[i - universe.MIN_BARS] <= day - universe.WINDOW:
            continue
        p = closes[i - 1]
        if p < minimum or closes[i - 2] <= 0:
            continue
        if gates.flag(p, values[i - 1] / p, closes[i - 2], None, False, jump):
            continue
        median = statistics.median(values[i - universe.DVOL_BARS:i])
        # Every gap before a positive decision close has already ended by that close.
        if median <= 0 or pl.holiday_gaps(starts, before, day, median) >= pl.HOLIDAY_GAPS:
            continue
        yield month, Candidate(ticker.upper(), first, median, tuple(values[i - 20:i]))


def collect(job):
    base, company, minimum, jump, cutoff = job
    name, ticker, first, _ = company
    dates, prices, volumes = lean._bars(base, company)
    stop = bisect_right(dates, cutoff)
    rows = list(candidates(ticker, first, dates, prices, volumes, minimum, jump, cutoff))
    return name, dates[stop - 1] if stop else None, rows, [INDEX[d] for d in dates[:stop] if d in INDEX]


def rank(rows, top, ceiling):
    """Tie-break by observed ticker and inception. Collapse duplicate vendor histories."""
    selected, tickers = [], set()
    seen = defaultdict(list)
    for row in sorted(rows, key=lambda x: (-x.liquidity, x.ticker, x.first)):
        if row.liquidity > ceiling or row.ticker in tickers:
            continue
        # Same final value within 1e-4 must be in this log bucket or an adjacent one.
        bucket = math.floor(math.log(max(1, row.fingerprint[-1])) * 1000)
        if any(lean.same_bars(row.fingerprint, fp) for k in range(bucket - 1, bucket + 2) for fp in seen[k]):
            continue
        seen[bucket].append(row.fingerprint)
        tickers.add(row.ticker)
        selected.append(row)
        if len(selected) == top:
            return selected
    raise ValueError(f"Only {len(selected)} distinct names qualify for {top} slots")


def write_month(path, month, rows):
    with (path / f"{month}.csv").open("x", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["month", "as_of", "rank", "security_id", "median_dollars"])
        for i, row in enumerate(rows, 1):
            writer.writerow([month, DECISIONS[month], i, row.key, round(row.liquidity, 4)])


def build(base, fund, cutoff, out, workers):
    if fund.market.exchange != "US":
        raise ValueError("Expected the US sleeve")
    if cutoff not in INDEX or cutoff < DECISIONS["2015-01"]:
        raise ValueError("Choose a supported US session at or after 2014-12-31")
    by_month, meta, breadth = defaultdict(list), {}, Counter()
    manifest = json.loads((base / "manifest.json").read_text())
    if manifest["market"] != "us":
        raise ValueError("US data required")
    companies = lean.companies(base)
    recorded = {c["map_file"]: c for t in manifest["tickers"] for c in t.get("companies", [])}
    if not recorded or set(recorded) != {c[0] for c in companies}:
        raise ValueError("Manifest and mapped histories differ")
    jobs = [(base, c, fund.universe.min_price, fund.gates.max_jump, cutoff) for c in companies]
    with ProcessPoolExecutor(workers) as pool:
        for company, result in zip(companies, pool.map(collect, jobs, chunksize=32), strict=True):
            name, last, rows, days = result
            breadth.update(days)
            if not rows:
                continue
            key, end = rows[0][1].key, company[3]
            if key in meta:
                raise ValueError(f"Ambiguous listing {key}")
            stale = (date.fromisoformat(cutoff) - date.fromisoformat(last)).days > lean.STALE_DAYS
            status = "ended" if end and end <= cutoff else "stale" if stale else "observed"
            meta[key] = dict(map=name, ticker=company[1].upper(), first=company[2], status=status, last=last, unreliable=recorded[name].get("unreliable", False))
            for month, row in rows:
                by_month[month].append(row)
    for i in range(INDEX[DECISIONS["2015-01"]] - universe.WINDOW + 1, INDEX[cutoff] + 1):
        if breadth[i] < MIN_BREADTH:
            raise ValueError(f"Thin or missing US session {DAYS[i]} ({breadth[i]})")
    inputs, audit = out / "monthly", out / "audit"
    inputs.mkdir(parents=True)
    (audit / "survivors").mkdir(parents=True)
    (audit / "listing_status.json").write_text(json.dumps(meta, sort_keys=True))
    summary, cohorts, review = {}, {}, []
    for month, asof in DECISIONS.items():
        if asof > cutoff:
            break
        rows = by_month[month]
        ceiling = pl.ceiling(sorted((r.liquidity for r in rows), reverse=True))
        selected = rank(rows, fund.universe.top, ceiling)
        write_month(inputs, month, selected)
        for i, row in enumerate(selected, 1):
            info = meta[row.key]
            entry = recorded[info["map"]]
            reasons = []
            if info["unreliable"]:
                reasons.append("manifest-unreliable")
            if any(d <= asof for d in entry.get("level_breaks", [])):
                reasons.append("past-level-break")
            if i <= 20:
                reasons.append("review-top-20")
            if reasons:
                review.append([month, i, row.key, row.ticker, "|".join(reasons)])
        cohorts[month] = [r.ticker for r in selected]
        control = rank([r for r in rows if meta[r.key]["status"] == "observed"], fund.universe.top, ceiling)
        write_month(audit / "survivors", month, control)
        changes = len({r.key for r in selected} - {r.key for r in control})
        summary[month] = dict(as_of=asof, candidates=len(rows), replaced=changes,
                              unreliable=sum(meta[r.key]["unreliable"] for r in selected),
                              **Counter(meta[r.key]["status"] for r in selected))
    (audit / "monthly.json").write_text(json.dumps(summary, indent=2))
    with (audit / "review.csv").open("x", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["month", "rank", "security_id", "ticker", "review"])
        writer.writerows(review)
    return cohorts


class Snapshot:
    """Read-only subset of the Lake interface for rebuilding saved desk decisions."""

    listing = Lake.listing
    universe = Lake.universe
    listing_date = Lake.listing_date

    def __init__(self, db):
        self.db = db


def check_snapshot(path, fund, cohorts, audit):
    """Keep the other vintage outside the historical universe, even when symbols match."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        lake = Snapshot(db)
        dates = [d for d, in db.execute("SELECT date FROM sessions ORDER BY date")]
        if not dates or dates != [d for d in DAYS if dates[0] <= d <= dates[-1]]:
            raise ValueError("Incomplete or unexpected snapshot calendar")
        results = {}
        for month, in db.execute("SELECT DISTINCT month FROM universe ORDER BY month"):
            asof = DECISIONS[month]
            if asof not in dates or month > dates[-1][:7]:
                raise ValueError(f"Missing prior session or future month {month}")
            rows = universe.build(fund, lake, month)
            if len(rows) != fund.universe.top or lake.universe(month) != dict(zip(rows, range(1, len(rows) + 1))):
                raise ValueError(f"Snapshot ranking mismatch in {month}")
            result = dict(as_of=asof, desk_tickers=rows)
            if month in cohorts:
                old = cohorts[month]
                result.update(common=len(set(old) & set(rows)), archive_only=sorted(set(old) - set(rows)),
                              snapshot_only=sorted(set(rows) - set(old)))
            results[month] = result
        data = dict(listing_date=lake.listing_date(), months=results)
        (audit / "snapshot.json").write_text(json.dumps(data, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="LEAN equity/usa directory")
    parser.add_argument("--fund", type=Path, default=Path("config/us.toml"))
    parser.add_argument("--cutoff", required=True, help="Last broadly covered session, YYYY-MM-DD")
    parser.add_argument("--snapshot", type=Path, help="Additional desk lake to audit separately")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out", type=Path, required=True, help="New private research directory")
    args = parser.parse_args()
    fund = config.load(args.fund)
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    cohorts = build(args.base, fund, args.cutoff, args.out, args.workers)
    if args.snapshot:
        check_snapshot(args.snapshot, fund, cohorts, args.out / "audit")
    result = dict(start=min(cohorts), end=max(cohorts), months=len(cohorts), per_month=fund.universe.top,
                  cutoff=args.cutoff, price_floor=fund.universe.min_price, usage="research only",
                  manifest_sha256=hashlib.sha256((args.base / "manifest.json").read_bytes()).hexdigest(),
                  fund_sha256=hashlib.sha256(args.fund.read_bytes()).hexdigest())
    (args.out / "summary.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
