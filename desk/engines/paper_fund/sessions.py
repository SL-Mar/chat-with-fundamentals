"""Scheduled cash sessions. Review before the last supported close and after exceptional closures.

https://www.nyse.com/markets/hours-calendars
https://www.euronext.com/en/trading/trading-hours-holidays

The publication window starts conservatively after regular trading, even on early closes.
"""
import datetime as dt
from zoneinfo import ZoneInfo

CLOSED = {
    ("us", 2026): "01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25".split(),
    ("us", 2027): "01-01 01-18 02-15 03-26 05-31 06-18 07-05 09-06 11-25 12-24".split(),
    ("fr", 2026): "01-01 04-03 04-06 05-01 12-25".split(),
    ("fr", 2027): "01-01 03-26 03-29".split(),
}
VENUES = {"us": ("America/New_York", dt.time(9, 30), dt.time(16, 0)),
          "fr": ("Europe/Paris", dt.time(9, 0), dt.time(17, 40))}


def trading(key: str, day: dt.date) -> bool:
    if (key, day.year) not in CLOSED:
        raise ValueError(f"unverified {key} calendar for {day.year}")
    return day.weekday() < 5 and day.isoformat()[5:] not in CLOSED[key, day.year]


def following(key: str, date: str) -> str:
    day = dt.date.fromisoformat(date)
    while True:
        day += dt.timedelta(days=1)
        if trading(key, day):
            return day.isoformat()


def window(key: str, date: str) -> tuple[dt.datetime, dt.datetime]:
    day = dt.date.fromisoformat(date)
    if not trading(key, day):
        raise ValueError(f"{date} is not a scheduled session")
    zone, opening, closing = VENUES[key]
    tz = ZoneInfo(zone)
    nxt = dt.date.fromisoformat(following(key, date))
    return dt.datetime.combine(day, closing, tz), dt.datetime.combine(nxt, opening, tz)


def timely(key: str, date: str, stamp: dt.datetime) -> bool:
    after, before = window(key, date)
    return stamp.tzinfo is not None and after <= stamp < before
