"""Fetch one market's tickers from EODHD and write them in LEAN's equity format, delisted names included."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import lean_format as lf
from .events import Series, series_from_payloads
from .repairs import Lineage, lineages
from .store import RawStore

RECENT_BARS = 5


@dataclass(frozen=True)
class Market:
    key: str          # our name: us, fr
    exchange: str     # EODHD exchange code
    lean: str         # LEAN market folder and Market name
    currency: str
    venues: frozenset = frozenset()  # listing venues kept (empty: all); EODHD's US list also holds OTC names
    checks: frozenset = frozenset()  # universe checks on value traded (plausibility.py)


MARKETS = {
    "us": Market("us", "US", "usa", "USD", frozenset({"NYSE", "NASDAQ", "NYSE MKT", "AMEX", "NYSE ARCA", "BATS"}),
                 frozenset({"ceiling", "holidays"})),
    "fr": Market("fr", "PA", "euronext", "EUR", checks=frozenset({"calendar"})),
}


def lean_ticker(market: Market, code: str) -> str:
    """LEAN's spelling: US share classes are BRK.B in LEAN and QuantConnect, BRK-B at EODHD."""
    return (code.replace("-", ".") if market.key == "us" else code).lower()


_US_NOT_SHARES = re.compile(r"-(WT|WS|U|UN|R|RT)$")       # NYSE-style warrant, unit and right suffixes
_NAME_NOT_SHARES = re.compile(r"\b(WTS?|WARRANTS?|RIGHTS?)\b", re.I)


def _is_share(market: Market, row: dict) -> bool:
    """EODHD files some warrants, rights and units as Common Stock (US: about 1,000 of 23,000)."""
    code, name = row["Code"], row.get("Name") or ""
    if market.key == "us" and (_US_NOT_SHARES.search(code) or (
            row.get("Exchange") == "NASDAQ" and len(code) == 5 and code[4] in "WRU")):  # NASDAQ fifth letter
        return False
    return not _NAME_NOT_SHARES.search(name)


def listing(store: RawStore, market: Market, delisted: bool) -> dict[str, dict]:
    """Common stocks of the exchange, keyed by code. EODHD lists delisted names separately."""
    return {r["Code"]: r for r in store.listing(market.exchange, delisted)
            if isinstance(r, dict) and r.get("Type") == "Common Stock" and isinstance(r.get("Code"), str)
            and (not market.venues or r.get("Exchange") in market.venues) and _is_share(market, r)}


def _vendor_gap(lin: Lineage) -> float:
    """Largest relative gap between our adjusted close and EODHD's, newest bars aside (the vendor can lag an ex-date)."""
    adj, vendor = lin.adjusted, lin.series.vendor_adjusted
    gaps = [abs(a / adj[-1] - v / vendor[-1]) / (v / vendor[-1]) for a, v in zip(adj, vendor) if v > 0] if vendor[-1] > 0 else []
    return max(gaps[:-RECENT_BARS] or gaps or [0.0])


def _cut(bars, start: str):
    return [b for b in bars if isinstance(b, dict) and str(b.get("date", "")) >= start] if isinstance(bars, list) else bars


def write_lineages(base: Path, ticker: str, parts: list[Lineage], delisted: bool) -> None:
    """One daily zip for the ticker (the companies' dates never overlap); a factor and a map file per company."""
    merged = Series(ticker)
    for lin in parts:
        for col in ("dates", "opens", "highs", "lows", "closes", "volumes"):
            getattr(merged, col).extend(getattr(lin.series, col))
    lf.write_daily_zip(base / "daily", ticker, merged)
    for lin in parts:
        s, name = lin.series, ticker + lin.suffix
        rows = lf.with_start_row(lf.factor_rows(s.dates, s.closes, lin.events), s.dates[0], s.closes[0])
        lf.write_factor_file(base / "factor_files", name, rows)
        ended = lin.suffix or delisted
        lf.write_map_file(base / "map_files", name, s.dates[0], s.dates[-1] if ended else None, ticker)


_OLD = re.compile(r"_old\d*$")


def base_code(code: str) -> str:
    """EODHD keeps an earlier holder of a reused ticker as <code>_old, <code>_old1, ... (US: about 1,500)."""
    return _OLD.sub("", code)


def _last_date(raw: dict) -> str:
    bars = raw["eod"] if isinstance(raw["eod"], list) else []
    return max((str(b.get("date", "")) for b in bars if isinstance(b, dict)), default="")


def _closes(raw: dict) -> dict[str, float]:
    bars = raw["eod"] if isinstance(raw["eod"], list) else []
    return {b["date"]: b["close"] for b in bars if isinstance(b, dict) and isinstance(b.get("close"), (int, float))}


def is_copy(old: dict, current: dict, min_common: int = 20) -> bool:
    """An _old code that repeats the current code's bars is the same company kept twice, not an
    earlier holder (EODHD's BBBY_old, labelled Bed Bath & Beyond, holds Overstock's bars)."""
    a, b = _closes(old), _closes(current)
    common = [d for d in a if d in b and b[d] > 0]
    return len(common) >= min_common and sum(abs(a[d] / b[d] - 1) < 0.005 for d in common) >= 0.95 * len(common)


def group_lineages(market: Market, codes: list[str], raws: dict[str, dict], start: str) -> tuple[list[Lineage], list[str]]:
    """Companies of every code sharing one ticker, oldest first, current holder last. EODHD can give the
    current code its holder's history from before it took the ticker (BBBY.US starts in 2002 with
    Overstock's bars): each code keeps only bars after the previous holder's last one. Also returns
    the _old codes skipped as copies of the current one."""
    current = [c for c in codes if c == base_code(c)]
    copies = {c for c in codes if c not in current and current and is_copy(raws[c], raws[current[0]])}
    codes = [c for c in codes if c not in copies]
    ordered = sorted((c for c in codes if c not in current), key=lambda c: _last_date(raws[c])) + current
    parts: list[Lineage] = []
    for code in ordered:
        after = parts[-1].series.dates[-1] if parts else ""
        raw = {k: _cut(v, max(start, after + "~") if after else start) for k, v in raws[code].items()}
        full = series_from_payloads(f"{code}.{market.exchange}", raw["eod"], raw["splits"], raw["div"])
        pieces = lineages(full)
        if pieces:
            pieces[-1].series.notes = full.notes
        parts += pieces
    for lin in parts:
        lin.suffix = ""
    for n, lin in enumerate(reversed(parts[:-1]), start=1):
        lin.suffix = f".{n}"
    return parts, sorted(copies)


def build_ticker(store: RawStore, market: Market, code: str | list[str], root: Path, delisted: bool = False,
                 start: str = "2000-01-01") -> dict:
    """Write daily zip, factor files and map files for one ticker (with its earlier holders' codes)."""
    codes = [code] if isinstance(code, str) else code
    head = base_code(codes[0])
    symbol = f"{head}.{market.exchange}"
    raws = {c: {k: store.history(c, market.exchange, k) for k in ("eod", "splits", "div")} for c in codes}
    parts, copies = group_lineages(market, codes, raws, start)
    if not parts:
        return dict(symbol=symbol, status="no_bars")
    all_notes = [n for p in parts for n in p.series.notes]
    ticker = lean_ticker(market, head)
    write_lineages(root / "equity" / market.lean, ticker, parts, delisted)
    last = parts[-1]
    dropped = sum(n.startswith("placeholder bar") for n in all_notes)
    notes = [n for n in all_notes if not n.startswith("placeholder bar")] + ([f"{dropped} placeholder bars dropped"] if dropped else [])
    companies = [dict(map_file=ticker + p.suffix, first=p.series.dates[0], last=p.series.dates[-1],
                      bars=len(p.series.dates), events=len(p.events), unreliable=p.unreliable, repairs=p.repairs,
                      **({"level_breaks": p.breaks} if p.breaks else {}))
                 for p in parts]
    return dict(symbol=symbol, status="ok", codes=[c for c in codes if c not in copies], copies_skipped=copies, bars=sum(c["bars"] for c in companies), first=parts[0].series.dates[0],
                last=last.series.dates[-1], delisted=delisted, adjustment="derived from declared splits and dividends",
                worst_vs_vendor=round(_vendor_gap(last), 6), unreliable=last.unreliable, companies=companies, notes=notes)


def build(store: RawStore, market_key: str, root: Path, codes: list[str] | None = None,
          include_delisted: bool = True, start: str = "2000-01-01") -> list[dict]:
    """Build the given codes (or the whole exchange) and write a manifest next to the data."""
    market = MARKETS[market_key]
    need_lists = codes is None or include_delisted  # named tickers without delisted names need no list
    live = listing(store, market, delisted=False) if need_lists else {}
    dead = listing(store, market, delisted=True) if include_delisted else {}
    wanted = codes or sorted(set(live) | set(dead))
    if codes is not None and include_delisted:  # a named ticker brings its earlier holders' codes
        wanted = sorted(set(wanted) | {c for c in dead if base_code(c) in set(wanted)})
    groups: dict[str, list[str]] = {}
    for code in wanted:
        groups.setdefault(base_code(code), []).append(code)
    reports = []
    for head, group in sorted(groups.items()):
        try:
            reports.append(build_ticker(store, market, group, root, delisted=(head in dead and head not in live) or head not in group, start=start))
        except ValueError as e:
            reports.append(dict(symbol=f"{head}.{market.exchange}", status="error", error=str(e)))
    manifest = root / "equity" / market.lean / "manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    # A partial rebuild updates its tickers and keeps the others' entries.
    previous = json.loads(manifest.read_text()).get("tickers", []) if manifest.exists() else []
    merged = {r["symbol"]: r for r in previous} | {r["symbol"]: r for r in reports}
    manifest.write_text(json.dumps(dict(market=market.key, lean_market=market.lean, source="EODHD", start=start,
                                        tickers=sorted(merged.values(), key=lambda r: r["symbol"])), indent=1))
    return reports
