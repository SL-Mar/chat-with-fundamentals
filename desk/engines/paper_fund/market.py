"""Read side of the lake: every query takes the decision date and never looks past it."""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable, NamedTuple

from .lake import Lake


class Bar(NamedTuple):
    open: float
    close: float
    volume: float
    flag: str | None


def sessions(lake: Lake, upto: str, count: int) -> list[str]:
    """The last `count` sessions up to and including the date, oldest first."""
    rows = lake.db.execute("SELECT date FROM sessions WHERE date <= ? ORDER BY date DESC LIMIT ?", (upto, count))
    return [d for d, in rows][::-1]


def day(lake: Lake, date: str) -> dict[str, Bar]:
    rows = lake.db.execute("SELECT code, open, close, volume, flag FROM bars WHERE date = ?", (date,))
    return {row[0]: Bar(*row[1:]) for row in rows}


def actions(lake: Lake, date: str) -> tuple[dict[str, float], dict[str, float]]:
    """Splits (new shares for one old) and dividends (cash a share) effective on the date."""
    return (dict(lake.db.execute("SELECT code, ratio FROM splits WHERE date = ?", (date,))),
            dict(lake.db.execute("SELECT code, amount FROM dividends WHERE date = ?", (date,))))


def last_close(lake: Lake, code: str, date: str) -> tuple[str, float] | None:
    """Date and close of the share's latest bar at or before the date."""
    return lake.db.execute("SELECT date, close FROM bars WHERE code = ? AND date <= ? ORDER BY date DESC LIMIT 1",
                           (code, date)).fetchone()


def high(lake: Lake, code: str, date: str, bars: int) -> float:
    row = lake.db.execute("SELECT max(close) FROM (SELECT close FROM bars WHERE code = ? AND date <= ? "
                          "ORDER BY date DESC LIMIT ?)", (code, date, bars)).fetchone()
    return row[0] or 0.0


def closes(lake: Lake, code: str, date: str, count: int) -> list[float]:
    """The share's last `count` closes up to the date, oldest first."""
    rows = lake.db.execute("SELECT close FROM bars WHERE code = ? AND date <= ? ORDER BY date DESC LIMIT ?",
                           (code, date, count))
    return [c for c, in rows][::-1]


def average_volume(lake: Lake, date: str, count: int = 20) -> dict[str, float]:
    """Mean volume of each share over the last `count` sessions (a session without a bar counts as zero)."""
    window = sessions(lake, date, count)
    if not window:
        return {}
    rows = lake.db.execute("SELECT code, sum(volume) FROM bars WHERE date BETWEEN ? AND ? GROUP BY code",
                           (window[0], date))
    return {code: total / len(window) for code, total in rows}


def series_at(lake: Lake, name: str, date: str, max_age_days: int = 10) -> float | None:
    """Latest value of a series at or before the date, unless it is stale."""
    row = lake.db.execute("SELECT value FROM series WHERE name = ? AND date <= ? AND date >= date(?, ?) "
                          "ORDER BY date DESC LIMIT 1", (name, date, date, f"-{max_age_days} days")).fetchone()
    return row[0] if row else None


def total_returns(lake: Lake, codes: Iterable[str], window: list[str], slack: int = 3) -> dict[str, float]:
    """Return of each share over the window of sessions, splits applied and dividends reinvested.

    A share needs a bar within `slack` sessions of each end (none allowed on a window shorter than 8)."""
    wanted, start, end = set(codes), window[0], window[-1]
    slack = slack if len(window) >= 8 else 0
    first_by, last_from = window[slack], window[-1 - slack]
    bars: dict[str, list[tuple[str, float]]] = defaultdict(list)
    if not wanted:
        return {}
    params = ",".join("?" * len(wanted))
    for code, date, close in lake.db.execute(
            f"SELECT code,date,close FROM bars WHERE code IN ({params}) AND date BETWEEN ? AND ? ORDER BY code,date",
            (*sorted(wanted), start, end)):
        bars[code].append((date, close))
    splits = {(c, d): r for c, d, r in lake.db.execute(
        "SELECT code, date, ratio FROM splits WHERE date > ? AND date <= ?", (start, end))}
    dividends = {(c, d): a for c, d, a in lake.db.execute(
        "SELECT code, date, amount FROM dividends WHERE date > ? AND date <= ?", (start, end))}
    out = {}
    for code, rows in bars.items():
        if rows[0][0] > first_by or rows[-1][0] < last_from:
            continue
        shares = 1.0
        for date, close in rows[1:]:
            shares *= splits.get((code, date), 1.0)
            shares *= 1 + dividends.get((code, date), 0.0) / close
        out[code] = shares * rows[-1][1] / rows[0][1] - 1
    return out


def untrusted(lake: Lake, start: str, end: str) -> set[str]:
    """Shares with a price move the steward could not explain inside the span: their return is not relied on."""
    return {code for code, in lake.db.execute(
        "SELECT DISTINCT code FROM bars WHERE date BETWEEN ? AND ? AND flag IN ('jump', 'split-mismatch', 'identity')",
        (start, end))}


def proxy_curve(lake: Lake, code: str, days: list[str]) -> dict[str, float]:
    """Total-return ETF proxy from the first valuation. Hide incomplete series."""
    if not days or sessions(lake, days[-1], len(days)) != days:
        return {}
    returns = daily_returns(lake, {code}, days).get(code, {})
    if set(returns) != set(days[1:]) or not last_close(lake, code, days[0]):
        return {}
    level = 100.0
    curve = {days[0]: level}
    for day in days[1:]:
        level *= 1 + returns[day]
        curve[day] = level
    return curve


def daily_returns(lake: Lake, codes: Iterable[str], window: list[str]) -> dict[str, dict[str, float]]:
    """Session by session total return of each share over the window. A day touching a doubtful bar is left out."""
    wanted = sorted(set(codes))
    marks = ",".join("?" * len(wanted))
    splits = {(c, d): r for c, d, r in lake.db.execute(
        f"SELECT code, date, ratio FROM splits WHERE date > ? AND date <= ? AND code IN ({marks})",
        (window[0], window[-1], *wanted))}
    dividends = {(c, d): a for c, d, a in lake.db.execute(
        f"SELECT code, date, amount FROM dividends WHERE date > ? AND date <= ? AND code IN ({marks})",
        (window[0], window[-1], *wanted))}
    out: dict[str, dict[str, float]] = defaultdict(dict)
    before: dict[str, tuple[float, bool, str]] = {}
    prior = dict(zip(window[1:], window))
    for code, date, close, flag in lake.db.execute(
            f"SELECT code, date, close, flag FROM bars WHERE date BETWEEN ? AND ? AND code IN ({marks}) ORDER BY code,date",
            (window[0], window[-1], *wanted)):
        clean = flag in (None, "no-volume")
        if code in before and clean and before[code][1] and close > 0 and prior.get(date) == before[code][2]:
            worth = (close + dividends.get((code, date), 0.0)) * splits.get((code, date), 1.0)
            out[code][date] = worth / before[code][0] - 1
        before[code] = (close, clean, date)
    return out
