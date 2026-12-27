"""The price lake: daily bars and corporate actions in SQLite, rebuilt only from stored snapshots."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS listing(code TEXT PRIMARY KEY, name TEXT NOT NULL, isin TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS bars(code TEXT NOT NULL, date TEXT NOT NULL, open REAL NOT NULL, high REAL NOT NULL,
  low REAL NOT NULL, close REAL NOT NULL, volume REAL NOT NULL, flag TEXT, PRIMARY KEY(code, date)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS bars_date ON bars(date);
CREATE TABLE IF NOT EXISTS splits(code TEXT NOT NULL, date TEXT NOT NULL, ratio REAL NOT NULL,
  PRIMARY KEY(code, date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS dividends(code TEXT NOT NULL, date TEXT NOT NULL, amount REAL NOT NULL,
  PRIMARY KEY(code, date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sessions(date TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS universe(month TEXT NOT NULL, code TEXT NOT NULL, rank INTEGER NOT NULL,
  PRIMARY KEY(month, code)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sector(code TEXT PRIMARY KEY, sector TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS earnings(code TEXT NOT NULL, report_date TEXT NOT NULL, timing TEXT NOT NULL,
  actual REAL, estimate REAL, PRIMARY KEY(code, report_date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS series(name TEXT NOT NULL, date TEXT NOT NULL, value REAL NOT NULL,
  PRIMARY KEY(name, date)) WITHOUT ROWID;
"""
Bar = tuple[str, float, float, float, float, float, str | None]  # code, open, high, low, close, volume, flag


class Lake:
    def __init__(self, path: Path, *, readonly: bool = False):
        if readonly:
            self.db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        if self.db.execute("SELECT 1 FROM sessions LIMIT 1").fetchone() is None:  # a lake from before this table
            with self.db:
                self.db.execute("INSERT INTO sessions SELECT DISTINCT date FROM bars")

    def close(self) -> None:
        self.db.close()

    def listing(self) -> dict[str, str]:
        """Code to ISIN of the shares we follow."""
        return dict(self.db.execute("SELECT code, isin FROM listing"))

    def listing_date(self) -> str:
        row = self.db.execute("SELECT value FROM meta WHERE key = 'listing_date'").fetchone()
        return row[0] if row else ""

    def replace_listing(self, rows: Iterable[tuple[str, str, str]], date: str) -> list[str]:
        """Store the new listing; return the codes whose ISIN changed (another company under the same code)."""
        rows, old = list(rows), self.listing()
        changed = sorted(code for code, _, isin in rows if old.get(code) and isin and old[code] != isin)
        with self.db:
            self.db.execute("DELETE FROM listing")
            self.db.executemany("INSERT INTO listing VALUES (?, ?, ?)", rows)
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('listing_date', ?)", (date,))
        return changed

    def _digest(self, queries: dict[str, tuple]) -> str:
        data = {name: self.db.execute(sql, args).fetchall() for name, (sql, args) in queries.items()}
        return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()

    def day_digest(self, date: str) -> str:
        """Normalized prices, flags and actions actually read by the accountant."""
        return self._digest({
            table: (f"SELECT * FROM {table} WHERE date=? ORDER BY code", (date,))
            for table in ("bars", "splits", "dividends")
        })

    def reference_digest(self, date: str, benchmark: str) -> str:
        """Pin the reference tables as seen by this decision, including calendar announcements."""
        return self._digest({
            "universe": ("SELECT * FROM universe WHERE month=? ORDER BY code", (date[:7],)),
            "sectors": ("SELECT * FROM sector ORDER BY code", ()),
            "listing": ("SELECT * FROM listing ORDER BY code", ()),
            "series": ("SELECT * FROM series WHERE date<=? ORDER BY name,date", (date,)),
            "earnings": ("SELECT * FROM earnings ORDER BY code,report_date", ()),
            "index": ("SELECT * FROM bars WHERE code=? AND date<=? ORDER BY date", (benchmark, date)),
        })

    def has_bars(self) -> bool:
        return self.db.execute("SELECT 1 FROM bars LIMIT 1").fetchone() is not None

    def previous(self, date: str) -> dict[str, tuple[float, float]]:
        """Close and value traded of each share in the last stored session before the date."""
        last = self.db.execute("SELECT max(date) FROM bars WHERE date < ?", (date,)).fetchone()[0]
        if last is None:
            return {}
        return {code: (close, close * volume) for code, close, volume in
                self.db.execute("SELECT code, close, volume FROM bars WHERE date = ?", (last,))}

    def add_day(self, date: str, bars: Iterable[Bar], splits: dict[str, float], dividends: dict[str, float]) -> None:
        """One session in one transaction. Re-running the same day replaces it."""
        with self.db:
            for table in ("bars", "splits", "dividends"):
                self.db.execute(f"DELETE FROM {table} WHERE date = ?", (date,))  # noqa: S608 (fixed table names)
            self.db.execute("INSERT OR IGNORE INTO sessions VALUES (?)", (date,))
            self.db.executemany("INSERT INTO bars VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                [(b[0], date, *b[1:]) for b in bars])
            self.db.executemany("INSERT INTO splits VALUES (?, ?, ?)", [(c, date, r) for c, r in splits.items()])
            self.db.executemany("INSERT INTO dividends VALUES (?, ?, ?)", [(c, date, a) for c, a in dividends.items()])

    def add_histories(self, batches: Iterable[tuple[str, list[tuple], dict[str, float], dict[str, float]]]) -> None:
        """Whole histories, one share at a time: (code, [(date, open, high, low, close, volume, flag)], splits
        by date, dividends by date). One transaction: a seed is complete or absent."""
        with self.db:
            for code, rows, splits, dividends in batches:
                self.db.executemany("INSERT INTO bars VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                    [(code, *row) for row in rows])
                self.db.executemany("INSERT OR IGNORE INTO sessions VALUES (?)", [(row[0],) for row in rows])
                self.db.executemany("INSERT INTO splits VALUES (?, ?, ?)", [(code, d, r) for d, r in splits.items()])
                self.db.executemany("INSERT INTO dividends VALUES (?, ?, ?)",
                                    [(code, d, a) for d, a in dividends.items()])

    def drop_thin_sessions(self, share: float) -> list[str]:
        """Remove dates holding fewer bars than `share` of the median date: a closed market on which a stray
        line printed is not a session. Returns the dates removed."""
        counts = self.db.execute("SELECT date, count(*) FROM bars GROUP BY date ORDER BY 2").fetchall()
        if not counts:
            return []
        floor = counts[len(counts) // 2][1] * share
        thin = sorted(date for date, n in counts if n < floor)
        with self.db:
            for table in ("bars", "splits", "dividends", "sessions"):
                self.db.executemany(f"DELETE FROM {table} WHERE date = ?", [(d,) for d in thin])  # noqa: S608
        return thin

    # Reference data: what the desks need besides bars.

    def add_benchmark(self, code: str, rows: Iterable[tuple]) -> None:
        """History of the index fund, only on dates that are sessions of this lake."""
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO bars SELECT ?, ?, ?, ?, ?, ?, ?, NULL WHERE EXISTS "
                "(SELECT 1 FROM sessions WHERE date = ?)", [(code, *row, row[0]) for row in rows])

    def add_series(self, name: str, rows: Iterable[tuple[str, float]]) -> None:
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO series VALUES (?, ?, ?)", [(name, d, v) for d, v in rows])

    def series_last_date(self, name: str) -> str:
        return self.db.execute("SELECT max(date) FROM series WHERE name = ?", (name,)).fetchone()[0] or ""

    def add_earnings(self, rows: Iterable[tuple[str, str, str, float | None, float | None]]) -> None:
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO earnings VALUES (?, ?, ?, ?, ?)", rows)

    def sectors(self) -> dict[str, str]:
        return dict(self.db.execute("SELECT code, sector FROM sector"))

    def add_sectors(self, sectors: dict[str, str]) -> None:
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO sector VALUES (?, ?)", sectors.items())

    def universe(self, month: str) -> dict[str, int]:
        """Code to rank (1 = most traded) of the month's members; empty when not decided yet."""
        return dict(self.db.execute("SELECT code, rank FROM universe WHERE month = ?", (month,)))

    def set_universe(self, month: str, codes: list[str]) -> None:
        with self.db:
            self.db.execute("DELETE FROM universe WHERE month = ?", (month,))
            self.db.executemany("INSERT INTO universe VALUES (?, ?, ?)",
                                [(month, code, rank) for rank, code in enumerate(codes, 1)])
