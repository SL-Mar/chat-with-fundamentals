"""Bars and corporate actions from EODHD payloads, and the backward adjustment that LEAN's factor files encode.

Convention (validated against EODHD's own adjusted closes on a US universe):
  split a/b at ex-date d   -> factor b/a for every bar before d (splits after the last bar still apply)
  dividend D at ex-date d  -> factor (C_ref - D) / C_ref, C_ref = last close before d
  dividends after the last bar are dropped; dividends above half the reference close are skipped
  adjusted(t) = close(t) * product of factors of events dated after t (1 at the latest bar)
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from typing import Any

SKIP_LARGE_DIVIDEND = 0.5
SENTINEL_PRICE = 999_990.0  # EODHD fills some missing sessions with 999999.9999


@dataclass
class Event:
    date: str
    factor: float
    kind: str  # "split", "div" or "break" (a level break neutralized by the build)


@dataclass
class Series:
    symbol: str
    dates: list[str] = field(default_factory=list)
    opens: list[float] = field(default_factory=list)
    highs: list[float] = field(default_factory=list)
    lows: list[float] = field(default_factory=list)
    closes: list[float] = field(default_factory=list)
    vendor_adjusted: list[float] = field(default_factory=list)
    volumes: list[int] = field(default_factory=list)
    splits: list[tuple[str, float, float]] = field(default_factory=list)
    volume_only_splits: list[tuple[str, float, float]] = field(default_factory=list)  # phantom for prices, real for volume
    dividends: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def parse_split(text: str) -> tuple[float, float] | None:
    try:
        a, b = (float(x) for x in str(text).split("/"))
    except (ValueError, TypeError):
        return None
    return (a, b) if a > 0 and b > 0 else None


def series_from_payloads(symbol: str, bars: Any, splits: Any, dividends: Any) -> Series:
    """Usable daily bars (close and adjusted close present), sorted, with declared events."""
    out = Series(symbol)
    rows = [b for b in bars if isinstance(b, dict) and b.get("close") and b.get("adjusted_close") is not None] if isinstance(bars, list) else []
    for b in sorted(rows, key=lambda r: r["date"]):
        close = float(b["close"])
        if close <= 0:
            continue
        if max(float(b.get(k) or 0) for k in ("open", "high", "low", "close", "adjusted_close")) >= SENTINEL_PRICE:
            out.notes.append(f"placeholder bar dropped on {b['date']}")
            continue
        out.dates.append(b["date"])
        out.closes.append(close)
        out.vendor_adjusted.append(float(b["adjusted_close"]))
        out.opens.append(float(b.get("open") or close))
        out.highs.append(float(b.get("high") or close))
        out.lows.append(float(b.get("low") or close))
        try:
            out.volumes.append(int(float(b.get("volume") or 0)))
        except (TypeError, ValueError):
            out.volumes.append(0)
    for s in splits if isinstance(splits, list) else []:
        parsed = parse_split(s.get("split", "")) if isinstance(s, dict) else None
        if parsed and isinstance(s.get("date"), str):
            out.splits.append((s["date"], *parsed))
        else:
            out.notes.append(f"unparseable split {s}")
    out.splits.sort()
    out.dividends = [d for d in dividends if isinstance(d, dict)] if isinstance(dividends, list) else []
    return out


def dividend_amount(record: dict[str, Any], splits: list[tuple[str, float, float]]) -> float | None:
    """Cash amount in the price units of the ex-date (un-adjusting EODHD's split-adjusted value if needed)."""
    raw, unadjust = (record.get("unadjustedValue"), False) if record.get("unadjustedValue") is not None else (record.get("value"), True)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if unadjust:
        for date, a, b in splits:
            if date > record["date"]:
                value *= a / b
    return value


def build_events(series: Series) -> list[Event]:
    if not series.dates:
        return []
    events = [Event(d, b / a, "split") for d, a, b in series.splits]
    for record in series.dividends:
        date = record.get("date")
        if not isinstance(date, str) or date > series.dates[-1]:
            continue
        value = dividend_amount(record, series.splits)
        i = bisect.bisect_left(series.dates, date) - 1
        if value is None or value <= 0 or i < 0:
            continue
        ref = series.closes[i]
        if value / ref > SKIP_LARGE_DIVIDEND:
            series.notes.append(f"dividend {date} skipped: {value / ref:.2f} of the close")
            continue
        events.append(Event(date, (ref - value) / ref, "div"))
    return sorted(events, key=lambda e: e.date)


def derive_adjusted(dates: list[str], closes: list[float], events: list[Event]) -> list[float]:
    out, factor, j = [0.0] * len(dates), 1.0, len(events) - 1
    for i in range(len(dates) - 1, -1, -1):
        while j >= 0 and events[j].date > dates[i]:
            factor *= events[j].factor
            j -= 1
        out[i] = closes[i] * factor
    return out
