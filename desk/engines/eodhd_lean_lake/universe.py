"""Monthly point-in-time universes from built LEAN data, and the survivorship bias they remove.

Membership at each month-end uses only bars up to that day:
  * the company has a bar on the month's last trading day,
  * at least MIN_HISTORY bars of its own history and a close of at least MIN_PRICE,
    counted from the company's last level break across which the value traded also jumps (or cannot
    be measured): the vendor's earlier prices are then on a wrong scale and their value traded is
    meaningless (Altran in 2000, Europlasma in 2022). A break with continuous value traded is a real
    price event (Atos's 2024 dilution) and changes nothing,
  * ranked by the median close x volume of its last DVOL_WINDOW bars; the top N are kept,
  * skipping a month whose value traded is not believable (plausibility.py): home-market data
    filed under a US code, whose gaps fall on its home market's holidays, a value traded far
    above any real company's, or on Paris another market's line that trades when Paris is closed.
No lifetime statistic is used, so a company that fails next year is selected exactly as an
investor would have selected it then. Companies flagged unreliable at build are never
selected. A delisted ticker that EODHD keeps as a copy of a renamed one (same bars) counts once.

Each company is a LEAN map file: an earlier holder of a reused ticker (fb.1) is its own company.
The universe file lists members by company id (the map file name in capitals) and describes each
company once: the ticker it traded under, its first and last bar, and whether it still trades.
To subscribe in LEAN or QuantConnect, resolve a company still trading by its ticker (renames map
backwards), and a company that has gone by its ticker as of its last bar: QuantConnect resolves
a bare ticker to whoever holds it today, which for a reused ticker is another company.

The report compares two equal-weight portfolios rebalanced monthly on the same rule:
every company listed at the time, and only the companies still listed at the end. A
company that delists after collapsing (last close under 1, or under half its one-year
high) loses HAIRCUT after its last close (Shumway 1997); others exit at the last close.
Monthly returns and no costs: a measure of the bias, not a strategy result.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import statistics
from bisect import bisect_left
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

from . import lean_format as lf
from . import plausibility as pl
from .build import MARKETS
from .repairs import BREAK_LOG

DVOL_WINDOW = 63
SCALE_WINDOW = 20  # bars each side of a level break used to compare the value traded
MIN_HISTORY = 126
MIN_PRICE = 1.0
PERF_DROP = 0.5
HAIRCUT = 0.30
STALE_DAYS = 20  # calendar days without a bar before the data end: the company has gone


def companies(base: Path) -> list[tuple[str, str, str, str | None]]:
    """(map file name, traded ticker, first date, end date or None if live) for every company."""
    out = []
    for f in sorted((base / "map_files").glob("*.csv")):
        rows = [r.split(",") for r in f.read_text().split() if r]
        if not rows or not (base / "daily" / f"{rows[0][1]}.zip").exists():
            continue
        iso = lambda d: f"{d[:4]}-{d[4:6]}-{d[6:]}"  # noqa: E731
        out.append((f.stem, rows[0][1], iso(rows[0][0]), None if rows[-1][0] == lf.FAR_FUTURE else iso(rows[-1][0])))
    return out


def _factors(base: Path, name: str) -> list[tuple[str, float, float]]:
    path = base / "factor_files" / f"{name}.csv"
    return lf.read_factor_file(base / "factor_files", name) if path.exists() else [(lf.FAR_FUTURE, 1.0, 1.0)]


def _bars(base: Path, company: tuple) -> tuple[list[str], list[float], list[int]]:
    """The company's own bars from its ticker's daily file (a reused ticker holds several companies)."""
    _, ticker, first, end = company
    dates, closes, volumes = lf.read_daily_bars(base / "daily", ticker)
    keep = [i for i, d in enumerate(dates) if d >= first and (end is None or d <= end)]
    return [dates[i] for i in keep], [closes[i] for i in keep], [volumes[i] for i in keep]


def bar_days(job: tuple) -> Counter:
    return Counter(_bars(Path(job[0]), job[1])[0])


_DAYS: list[str] = []


def _set_days(days: list[str]) -> None:
    global _DAYS
    _DAYS = days


def company_months(job: tuple) -> dict | None:
    """Per month: last bar date, close, adjusted close, trailing median value traded, history, fingerprint.
    History counts bars from the company's last scale break, if any. Also the company's short gaps
    in trading and its trades on days the market was closed, on the market days set by _set_days."""
    base, (name, ticker, first, end), breaks = Path(job[0]), job[1], job[2]
    dates, closes, volumes = _bars(base, job[1])
    if not dates:
        return None
    rows = _factors(base, name)
    keys = [r[0] for r in rows]
    adj = [c * rows[bisect_left(keys, lf.ymd(d))][1] * rows[bisect_left(keys, lf.ymd(d))][2] for d, c in zip(dates, closes)]
    value = [c * v for c, v in zip(closes, volumes)]
    since = scale_break(dates, value, breaks or [])
    months = {}
    for i, d in enumerate(dates):
        if i + 1 < len(dates) and dates[i + 1][:7] == d[:7]:
            continue
        window = value[max(0, i - DVOL_WINDOW + 1):i + 1]
        months[d[:7]] = dict(date=d, close=closes[i], adj=adj[i], dvol=statistics.median(window), history=i + 1 - since,
                             print=tuple(window[-20:]))
    peak = max(adj[-252:])
    gap_days, gap_before = pl.gaps(dates, value, _DAYS, DVOL_WINDOW)
    return dict(name=name, ticker=ticker.upper(), end=end, first=dates[0], last=dates[-1], months=months,
                performance=closes[-1] < MIN_PRICE or adj[-1] < PERF_DROP * peak, gap_days=gap_days, gap_before=gap_before,
                closed_days=pl.closed_days(dates, value, _DAYS))


def level_breaks(manifest: dict) -> dict[str, list[str]]:
    """Map file name -> dates of its level breaks, from the build manifest."""
    return {c["map_file"]: c["level_breaks"] for t in manifest.get("tickers", []) for c in t.get("companies", [])
            if c.get("level_breaks")}


def scale_break(dates: list[str], value: list[float], breaks: list[str]) -> int:
    """Index of the first bar after the last break across which the value traded jumps beyond the
    level-break threshold (or is zero on one side): bars before it are on a wrong price scale."""
    since = 0
    for b in breaks:
        k = bisect_left(dates, b)
        before = statistics.median(value[max(0, k - SCALE_WINDOW):k] or [0.0])
        after = statistics.median(value[k:k + SCALE_WINDOW] or [0.0])
        if before <= 0 or after <= 0 or abs(math.log(after / before)) > BREAK_LOG:
            since = k
    return since


def load(base: Path, workers: int, breaks: dict[str, list[str]] | None = None) -> tuple[list[dict], list[str]]:
    """Every company's monthly records, and the market's trading days."""
    breaks = breaks or {}
    jobs = [(str(base), c, breaks.get(c[0])) for c in companies(base)]
    counts: Counter = Counter()
    with Pool(workers) as pool:
        for c in pool.imap_unordered(bar_days, jobs, chunksize=32):
            counts.update(c)
    days = pl.market_days(counts)
    with Pool(workers, initializer=_set_days, initargs=(days,)) as pool:
        return [r for r in pool.imap_unordered(company_months, jobs, chunksize=32) if r], days


def month_ends(data: list[dict]) -> dict[str, str]:
    """Each month's last trading day: the most common last bar of the month across companies."""
    votes: dict[str, Counter] = defaultdict(Counter)
    for c in data:
        for m, s in c["months"].items():
            votes[m][s["date"]] += 1
    return {m: v.most_common(1)[0][0] for m, v in sorted(votes.items())}


def same_bars(a: tuple, b: tuple, tol: float = 1e-4) -> bool:
    """Two fingerprints of value traded match to rounding (Total kept by EODHD as FP and TTE)."""
    return len(a) == len(b) and all(abs(x - y) <= tol * max(abs(x), abs(y), 1.0) for x, y in zip(a, b))


def _eligible(s: dict, end: str | None) -> bool:
    return s["date"] == end and s["history"] >= MIN_HISTORY and s["close"] >= MIN_PRICE and s["dvol"] > 0


def ceilings(data: list[dict], ends: dict[str, str], unreliable: set[str]) -> dict[str, float]:
    """Each month's highest believable value traded, from every eligible company listed then."""
    dvols: dict[str, list[float]] = defaultdict(list)
    for c in data:
        if c["name"] not in unreliable:
            for m, s in c["months"].items():
                if _eligible(s, ends.get(m)):
                    dvols[m].append(s["dvol"])
    return {m: pl.ceiling(sorted(v, reverse=True)) for m, v in dvols.items()}


def select(data: list[dict], ends: dict[str, str], top: int, unreliable: set[str], survivors_only: bool,
           first_month: str, limits: dict[str, float] | None, days: list[str], rules: frozenset = frozenset(),
           skipped: dict | None = None) -> dict[str, list[dict]]:
    """{decision date: ranked members}; members are company records. A month whose value traded is not
    believable under `rules` (limits: each month's ceiling) is passed over; `skipped` collects (reason, month)."""
    by_month: dict[str, list] = defaultdict(list)
    for c in data:
        if c["name"] in unreliable or (survivors_only and not c["alive"]):
            continue
        for m, s in c["months"].items():
            if m >= first_month and _eligible(s, ends.get(m)):
                by_month[m].append((s["dvol"], c["alive"], c["name"], c))
    out = {}
    for m, ranked in sorted(by_month.items()):
        chosen: list[dict] = []
        day = bisect_left(days, ends[m])
        for dvol, _, _, c in sorted(ranked, key=lambda x: (-x[0], not x[1], x[2])):
            why = rules and pl.implausible(c["gap_days"], c["gap_before"], c["closed_days"], day, dvol,
                                           (limits or {}).get(m, float("inf")), rules)
            if why:
                if skipped is not None:
                    skipped.setdefault(c["name"], []).append((why, m))
                continue
            fp = c["months"][m]["print"]
            twin = next((k for k, s in enumerate(chosen) if same_bars(fp, s["months"][m]["print"])), None)
            if twin is not None:  # a renamed company kept twice by the vendor: keep the one still listed
                if c["alive"] and not chosen[twin]["alive"]:
                    chosen[twin] = c
                continue
            if len(chosen) == top:
                break
            chosen.append(c)
        out[ends[m]] = chosen
    return out


def _next_return(c: dict, month: str, next_month: str) -> float:
    """Held from this month-end to the next; a company whose final bar comes first exits there."""
    s = c["months"][month]
    end = c["months"].get(next_month, s)  # no bar next month: a halt, or delisted on the decision day
    r = end["adj"] / s["adj"]
    if not c["alive"] and end["date"] == c["last"] and c["performance"]:
        r *= 1 - HAIRCUT
    return r - 1


def equal_weight(members: dict[str, list[dict]]) -> list[float]:
    dates = sorted(members)
    rets = []
    for d, nxt in zip(dates, dates[1:]):
        names = members[d]
        rets.append(sum(_next_return(c, d[:7], nxt[:7]) for c in names) / len(names) if names else 0.0)
    return rets


def _summary(rets: list[float]) -> dict:
    wealth = 1.0
    for r in rets:
        wealth *= 1 + r
    years = len(rets) / 12
    return dict(total_return=round(wealth - 1, 4), annual_return=round(wealth ** (1 / years) - 1, 4) if years else None)


def build_universe(root: Path, lean_market: str, top: int, start: str, workers: int = 8,
                   checks: frozenset | None = None, *, output: Path | None = None) -> dict[str, Path]:
    """checks: the plausibility checks applied (default: the market's own, build.MARKETS)."""
    if checks is None:
        checks = next((m.checks for m in MARKETS.values() if m.lean == lean_market), frozenset())
    base = root / "equity" / lean_market
    manifest = json.loads((base / "manifest.json").read_text()) if (base / "manifest.json").exists() else {}
    unreliable = {c["map_file"] for t in manifest.get("tickers", []) for c in t.get("companies", []) if c.get("unreliable")}
    data, days = load(base, workers, level_breaks(manifest))
    latest = Counter(c["last"] for c in data if c["end"] is None)
    if not latest:
        raise ValueError("No current listings in the LEAN archive.")
    data_end = latest.most_common(1)[0][0]
    cutoff = (dt.date.fromisoformat(data_end) - dt.timedelta(days=STALE_DAYS)).isoformat()
    for c in data:
        c["alive"] = c["end"] is None and c["last"] >= cutoff
    ends = month_ends(data)
    ends = {m: d for m, d in ends.items() if d <= data_end}
    first_month = start[:7]
    limits = ceilings(data, ends, unreliable) if "ceiling" in checks else None
    skipped: dict[str, list] = {}
    sets = {kind: select(data, ends, top, unreliable, kind == "survivors", first_month, limits, days, checks,
                         skipped if kind == "all" else None) for kind in ("all", "survivors")}
    folder = output if output is not None else root / "universes"
    folder.mkdir(parents=True, exist_ok=True)
    rules = dict(rebalance="last trading day of each month", rank=f"median close x volume, last {DVOL_WINDOW} bars",
                 min_history_bars=MIN_HISTORY, min_close=MIN_PRICE, top=top, unreliable_never_selected=True,
                 history_counted_from_last_scale_break=True,
                 implausible_months_skipped=pl.describe(checks))
    paths = {}
    for kind, members in sets.items():
        path = folder / f"{lean_market}-top{top}-{kind}.json"
        path.write_text(json.dumps(dict(market=lean_market, universe=kind, rules=rules, data_end=data_end,
                                        members={d: [c["name"].upper() for c in ms] for d, ms in members.items()},
                                        companies={c["name"].upper(): dict(ticker=c["ticker"], first=c["first"], last=c["last"], alive=c["alive"])
                                                   for ms in members.values() for c in ms})))
        paths[kind] = path
    a, s = (equal_weight(sets[k]) for k in ("all", "survivors"))
    ever = {c["name"]: c for ms in sets["all"].values() for c in ms}
    by_year: dict[str, dict] = defaultdict(lambda: dict(months=0, members=0, later_delisted=0))
    for d, ms in sets["all"].items():
        y = by_year[d[:4]]
        y["months"] += 1
        y["members"] += len(ms)
        y["later_delisted"] += sum(not c["alive"] for c in ms)
    report = dict(market=lean_market, data_end=data_end, rules=rules, companies=len(data),
                  companies_unreliable=len(unreliable), members_ever=len(ever),
                  members_ever_delisted=sum(not c["alive"] for c in ever.values()),
                  members_ever_performance_delisted=sum(not c["alive"] and c["performance"] for c in ever.values()),
                  equal_weight=dict(all_listed=_summary(a), survivors_only=_summary(s), months=len(a),
                                    method="monthly rebalance, no costs, performance delistings -30% after the last close"),
                  dead_share_by_year={y: round(v["later_delisted"] / max(1, v["members"]), 4) for y, v in sorted(by_year.items())},
                  implausible=pl.summary(skipped, {c["name"]: c["alive"] for c in data}, checks))
    ea, es = report["equal_weight"]["all_listed"]["annual_return"], report["equal_weight"]["survivors_only"]["annual_return"]
    report["equal_weight"]["survivorship_gap_per_year"] = round(es - ea, 4) if ea is not None and es is not None else None
    paths["report"] = folder / f"{lean_market}-top{top}-report.json"
    paths["report"].write_text(json.dumps(report, indent=1))
    return paths
