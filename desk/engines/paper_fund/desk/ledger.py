"""The paper ledger: append-only entries, with positions and cash kept alongside and recomputed to check them."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY, date TEXT NOT NULL, kind TEXT NOT NULL,
  code TEXT NOT NULL, shares REAL NOT NULL, price REAL NOT NULL, cash REAL NOT NULL);
CREATE TABLE IF NOT EXISTS positions(code TEXT PRIMARY KEY, shares REAL NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS balance(id INTEGER PRIMARY KEY CHECK (id = 1), cash REAL NOT NULL);
CREATE TABLE IF NOT EXISTS nav(date TEXT PRIMARY KEY, value REAL NOT NULL, cash REAL NOT NULL,
  long REAL NOT NULL, short REAL NOT NULL, ret REAL NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS settlements(
  date TEXT PRIMARY KEY, source TEXT NOT NULL, payload TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS seals(
  date TEXT PRIMARY KEY, digest TEXT NOT NULL) WITHOUT ROWID;
INSERT OR IGNORE INTO balance VALUES (1, 0);
"""
KINDS = frozenset({"capital", "buy", "sell", "cost", "tax", "dividend", "split", "interest", "borrow", "delist"})
DUST = 1e-9


class Ledger:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def post(self, date: str, kind: str, code: str = "", shares: float = 0.0, price: float = 0.0,
             cash: float = 0.0) -> None:
        """One entry: a change in shares, in cash, or both. The caller holds the transaction."""
        if kind not in KINDS:
            raise ValueError(f"unknown ledger entry {kind!r}")
        self.db.execute("INSERT INTO entries(date, kind, code, shares, price, cash) VALUES (?, ?, ?, ?, ?, ?)",
                        (date, kind, code, shares, price, cash))
        if shares:
            self.db.execute("INSERT INTO positions VALUES (?, ?) ON CONFLICT(code) DO UPDATE SET "
                            "shares = shares + excluded.shares", (code, shares))
            self.db.execute("DELETE FROM positions WHERE abs(shares) < ?", (DUST,))
        if cash:
            self.db.execute("UPDATE balance SET cash = cash + ?", (cash,))

    def empty(self) -> bool:
        return self.db.execute("SELECT 1 FROM entries LIMIT 1").fetchone() is None

    def positions(self) -> dict[str, float]:
        return dict(self.db.execute("SELECT code, shares FROM positions ORDER BY code"))

    def cash(self) -> float:
        return self.db.execute("SELECT cash FROM balance").fetchone()[0]

    def settled(self, date: str, source: str) -> tuple[dict, dict] | None:
        row = self.db.execute("SELECT source, payload FROM settlements WHERE date=?", (date,)).fetchone()
        if row is None:
            return None
        if row[0] != source:
            raise ValueError(f"{date} already settled with different inputs")
        fills, nav = json.loads(row[1])
        return fills, nav

    def remember(self, date: str, source: str, fills: dict, nav: dict) -> None:
        payload = json.dumps([fills, nav], sort_keys=True, allow_nan=False)
        self.db.execute("INSERT INTO settlements VALUES (?, ?, ?)", (date, source, payload))

    def seal(self, date: str, digest: str) -> None:
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO seals VALUES (?, ?)", (date, digest))
            if self.db.execute("SELECT digest FROM seals WHERE date=?", (date,)).fetchone()[0] != digest:
                raise ValueError(f"seal mismatch for {date}")

    def replay(self) -> tuple[dict[str, float], float]:
        """Positions and cash computed a second way: from the entries alone."""
        shares = {code: total for code, total in self.db.execute(
            "SELECT code, sum(shares) FROM entries WHERE code != '' GROUP BY code") if abs(total) >= DUST}
        return shares, self.db.execute("SELECT coalesce(sum(cash), 0) FROM entries").fetchone()[0]

    def navs(self) -> list[tuple[str, float]]:
        return self.db.execute("SELECT date, value FROM nav ORDER BY date").fetchall()

    def record_nav(self, date: str, value: float, cash: float, long: float, short: float, ret: float) -> None:
        self.db.execute("INSERT INTO nav VALUES (?, ?, ?, ?, ?, ?)", (date, value, cash, long, short, ret))
