"""Register a non-US equity market in a LEAN Data folder: market hours and symbol properties.

LEAN ships market hours for US and Indian equities only. For Euronext Paris we add an
`Equity-euronext-[*]` entry (Europe/Paris, continuous trading 09:00 to 17:30, Euronext holidays)
and a symbol-properties row (EUR, tick 0.01, lot 1). The algorithm must also register the market
name once with Market.add (see examples/).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

MARKET_CODE = {"euronext": 401}  # identifier passed to Market.add; outside LEAN's built-in range


def easter(year: int) -> dt.date:
    """Gregorian Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month = (h + m - 7 * n + 114) // 31
    day = (h + m - 7 * n + 114) % 31 + 1
    return dt.date(year, month, day)


def euronext_holidays(first: int = 2000, last: int = 2035) -> list[dt.date]:
    """Weekday closures common to the Euronext cash markets: New Year, Good Friday, Easter Monday, 1 May, 25 and 26 December."""
    out = []
    for y in range(first, last + 1):
        e = easter(y)
        for d in (dt.date(y, 1, 1), e - dt.timedelta(days=2), e + dt.timedelta(days=1), dt.date(y, 5, 1), dt.date(y, 12, 25), dt.date(y, 12, 26)):
            if d.weekday() < 5:
                out.append(d)
    return sorted(out)


def euronext_entry() -> dict:
    session = [{"start": "07:15:00", "end": "09:00:00", "state": "premarket"},
               {"start": "09:00:00", "end": "17:30:00", "state": "market"},
               {"start": "17:30:00", "end": "17:40:00", "state": "postmarket"}]
    early = {f"{d.month}/{d.day}/{d.year}": "14:05:00" for y in range(2000, 2036)
             for d in (dt.date(y, 12, 24), dt.date(y, 12, 31)) if d.weekday() < 5}
    return {"dataTimeZone": "Europe/Paris", "exchangeTimeZone": "Europe/Paris",
            "sunday": [], "saturday": [], **{day: session for day in ("monday", "tuesday", "wednesday", "thursday", "friday")},
            "holidays": [f"{d.month}/{d.day}/{d.year}" for d in euronext_holidays()], "earlyCloses": early}


PROPERTIES_ROW = "euronext,[*],equity,,EUR,1,0.01,1"


def install_market(market: str, lean_data: Path) -> dict:
    """Add the market to market-hours-database.json and symbol-properties-database.csv; idempotent."""
    if market != "fr":
        return {"market": market, "changed": False, "note": "LEAN already ships this market"}
    hours = lean_data / "market-hours" / "market-hours-database.json"
    props = lean_data / "symbol-properties" / "symbol-properties-database.csv"
    if not hours.is_file() or not props.is_file():
        raise FileNotFoundError(f"{lean_data} is not a LEAN Data folder (market-hours/ and symbol-properties/ are needed)")
    db = json.loads(hours.read_text())
    db["entries"]["Equity-euronext-[*]"] = euronext_entry()
    hours.write_text(json.dumps(db, indent=2))
    lines = [l for l in props.read_text().splitlines() if not l.startswith("euronext,[*],equity,")]
    props.write_text("\n".join(lines + [PROPERTIES_ROW]) + "\n")
    return {"market": "euronext", "changed": True, "holidays": len(db["entries"]["Equity-euronext-[*]"]["holidays"])}
