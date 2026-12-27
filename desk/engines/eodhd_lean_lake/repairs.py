"""Repair vendor defects instead of dropping the stock.

Dropping a stock because its data looks wrong is not neutral: on EODHD US data, such
exclusions hit delisted companies 2.5 times more often than live ones (21.8% against
8.9%), which rebuilds the survivorship bias this tool exists to remove. So every
defect is repaired, recorded in the manifest, and the company stays in the data:

  placeholder bars          dropped bar by bar (events.series_from_payloads)
  phantom split             a declared split with no matching price jump: ignored
  foreign events            splits dated more than a year after the last bar: ignored
  reused ticker             a gap of a year or more with a price level shift: the earlier
                            company becomes its own LEAN security (map file <ticker>.1)
  bad prints                a jump undone within 60 bars by an opposite jump of similar size
                            (one bad print, or a run quoted in the wrong unit): bars dropped
  level break               a remaining one-day move beyond x50: an adjustment event that
                            makes the move contribute no return (factor file)
  volume basis              volume the vendor already split-adjusted: restored to raw shares
  open, high, low           bad opens and extremes beyond x3 capped, inverted bars widened

A company with more than 5% of its bars repaired is flagged unreliable: it stays in the
data, and the universe command never selects it.
"""
from __future__ import annotations

import bisect
import datetime as dt
import math
import statistics
from dataclasses import dataclass, field

from .events import SENTINEL_PRICE, Event, Series, build_events, derive_adjusted

PHANTOM_MIN_LOG = 0.20
FOREIGN_EVENT_DAYS = 365
REUSE_GAP_DAYS = 365
REUSE_SHIFT_LOG = 1.2
SHORT_LOG = math.log(3.0)
LONG_LOG = math.log(5.0)
BREAK_LOG = math.log(50.0)
MAX_SEGMENT = 60
SIZE_TOL = 0.35
OHLC_RATIO = 3.0
UNRELIABLE_SHARE = 0.05
COLUMNS = ("dates", "opens", "highs", "lows", "closes", "vendor_adjusted", "volumes")


@dataclass
class Lineage:
    """One company's bars, events and repairs. suffix '' is the current holder of the ticker."""
    series: Series
    events: list[Event]
    adjusted: list[float]
    suffix: str = ""
    repairs: dict = field(default_factory=dict)

    @property
    def unreliable(self) -> bool:
        return bool(self.repairs.get("unreliable"))

    @property
    def breaks(self) -> list[str]:
        """Dates of the level breaks the build neutralized."""
        return sorted(e.date for e in self.events if e.kind == "break")


def _count(rep: dict, key: str, n: int = 1) -> None:
    if n:
        rep[key] = rep.get(key, 0) + n


def _days(a: str, b: str) -> int:
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def drop_foreign_events(s: Series, rep: dict) -> None:
    keep = [e for e in s.splits if e[0] <= s.dates[-1] or _days(s.dates[-1], e[0]) <= FOREIGN_EVENT_DAYS]
    _count(rep, "foreign_event_ignored", len(s.splits) - len(keep))
    s.splits = keep


def drop_phantom_splits(s: Series, rep: dict) -> None:
    kept = []
    for d, a, b in s.splits:
        expected = math.log(b / a)
        i = bisect.bisect_left(s.dates, d)
        if abs(expected) < PHANTOM_MIN_LOG or i <= 0 or i >= len(s.dates):
            kept.append((d, a, b))
            continue
        rets = [math.log(s.closes[k] / s.closes[k - 1]) for k in range(max(1, i - 5), min(len(s.dates), i + 6))]
        if any(abs(r - expected) < 0.5 * abs(expected) for r in rets):
            kept.append((d, a, b))
        else:
            _count(rep, "phantom_split_ignored")
            if _vendor_applied(s, i, expected):
                s.volume_only_splits.append((d, a, b))
    s.splits = kept


def _vendor_applied(s: Series, i: int, expected: float) -> bool:
    """EODHD's adjusted close moves against its close by the split ratio at the split: the vendor applied
    the split to adjusted prices and volume though not to raw prices (Atos's 2024 rights issue).
    When its prices already include the split (Euro Disney's 2007 one), the ratio does not move."""
    def ratio(k: int) -> float | None:
        c, v = s.closes[k], s.vendor_adjusted[k]
        return v / c if c > 0 and 0 < v < SENTINEL_PRICE else None
    pre, post = ratio(i - 1), ratio(i)
    return pre is not None and post is not None and abs(math.log(pre / post) - expected) < 0.5 * abs(expected)


def reuse_cuts(s: Series) -> list[int]:
    """Bar indices where another company starts trading under the same ticker."""
    cuts = []
    for i in range(1, len(s.dates)):
        if _days(s.dates[i - 1], s.dates[i]) < REUSE_GAP_DAYS:
            continue
        before, after = statistics.median(s.closes[max(0, i - 10):i]), statistics.median(s.closes[i:i + 10])
        if abs(math.log(after / before)) >= REUSE_SHIFT_LOG and not any(s.dates[i - 1] < d <= s.dates[i] for d, _, _ in s.splits):
            cuts.append(i)
    return cuts


def _piece(s: Series, lo: int, hi: int, final: bool) -> Series:
    p = Series(s.symbol, **{c: getattr(s, c)[lo:hi] for c in COLUMNS})
    first, last = p.dates[0], p.dates[-1]
    p.splits = [e for e in s.splits if e[0] > first and (final or e[0] <= last)]
    p.dividends = [d for d in s.dividends if isinstance(d.get("date"), str) and first < d["date"] <= last]
    return p


def restore_raw_volume(s: Series, rep: dict) -> None:
    """If volume does not jump at large splits, the vendor already split-adjusted it."""
    splits = sorted(e for e in s.splits + s.volume_only_splits if e[0] <= s.dates[-1])  # a later split restores nothing
    votes = []
    for d, a, b in splits:
        i = bisect.bisect_left(s.dates, d)
        if abs(math.log(a / b)) < math.log(1.5) or i < 20 or i + 20 > len(s.dates):
            continue
        pre, post = statistics.median(s.volumes[i - 20:i]), statistics.median(s.volumes[i:i + 20])
        if pre > 0 and post > 0:
            jump = math.log(post / pre)
            votes.append(abs(jump - math.log(a / b)) > abs(jump))
    if votes and sum(votes) * 2 > len(votes):
        for d, a, b in splits:
            for k in range(bisect.bisect_left(s.dates, d)):
                s.volumes[k] = int(round(s.volumes[k] * b / a))
        _count(rep, "volume_unadjusted")


def _bracket(adj: list[float]) -> tuple[int, int] | None:
    r = [math.log(adj[k] / adj[k - 1]) for k in range(1, len(adj))]
    for i, ri in enumerate(r):
        if abs(ri) <= SHORT_LOG:
            continue
        for j in range(i + 1, min(len(r), i + 1 + MAX_SEGMENT)):
            limit = SHORT_LOG if j - i <= 2 else LONG_LOG
            if abs(ri) > limit and ri * r[j] < 0 and abs(abs(r[j]) - abs(ri)) <= SIZE_TOL * abs(ri):
                return i + 1, j + 1
    return None


def drop_bad_prints(s: Series, adj: list[float]) -> int:
    dropped = 0
    for _ in range(500):
        span = _bracket(adj)
        if span is None:
            break
        lo, hi = span
        for col in [getattr(s, c) for c in COLUMNS] + [adj]:
            del col[lo:hi]
        dropped += hi - lo
    return dropped


def level_breaks(dates: list[str], adj: list[float]) -> list[Event]:
    return [Event(dates[k], adj[k] / adj[k - 1], "break") for k in range(1, len(adj))
            if abs(math.log(adj[k] / adj[k - 1])) > BREAK_LOG]


def repair_ohlc(s: Series, rep: dict) -> None:
    def away(x: float, ref: float) -> bool:
        return x > ref * OHLC_RATIO or x < ref / OHLC_RATIO
    for k, c in enumerate(s.closes):
        if away(s.opens[k], c) and away(s.opens[k], s.closes[k - 1] if k else c):
            s.opens[k] = c
            _count(rep, "ohlc_open_replaced")
        top, bot = max(s.opens[k], c), min(s.opens[k], c)
        if s.highs[k] > top * OHLC_RATIO or s.lows[k] < bot / OHLC_RATIO:
            s.highs[k] = top if s.highs[k] > top * OHLC_RATIO else s.highs[k]
            s.lows[k] = bot if s.lows[k] < bot / OHLC_RATIO else s.lows[k]
            _count(rep, "ohlc_extreme_capped")
        if s.highs[k] < top or s.lows[k] > bot:
            s.highs[k], s.lows[k] = max(s.highs[k], top), min(s.lows[k], bot)
            _count(rep, "ohlc_inverted_widened")


def lineages(s: Series) -> list[Lineage]:
    """Split one ticker's history into repaired companies, current holder last."""
    if not s.dates:
        return []
    shared: dict = {}
    drop_foreign_events(s, shared)
    bounds = [0, *reuse_cuts(s), len(s.dates)]
    out = []
    for k in range(len(bounds) - 1):
        final = k == len(bounds) - 2
        p = _piece(s, bounds[k], bounds[k + 1], final)
        rep = dict(shared) if final else {}
        _count(rep, "ticker_reuse_split", len(bounds) - 2 if final else 0)
        drop_phantom_splits(p, rep)
        restore_raw_volume(p, rep)
        n0 = len(p.dates)
        adj = derive_adjusted(p.dates, p.closes, build_events(p))
        bad = drop_bad_prints(p, adj)
        breaks = level_breaks(p.dates, adj)
        _count(rep, "bad_print_bar_dropped", bad)
        _count(rep, "level_break_neutralized", len(breaks))
        if (bad + len(breaks)) / n0 > UNRELIABLE_SHARE:
            rep["unreliable"] = 1
        repair_ohlc(p, rep)
        events = sorted(build_events(p) + breaks, key=lambda e: e.date)
        if p.dates:
            out.append(Lineage(p, events, derive_adjusted(p.dates, p.closes, events), "", rep))
    for n, lin in enumerate(reversed(out[:-1]), start=1):
        lin.suffix = f".{n}"  # LEAN names an earlier holder of a ticker <ticker>.1, <ticker>.2, ...
    return out
