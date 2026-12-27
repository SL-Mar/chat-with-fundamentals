"""Run both paper books against generated prices without touching private data."""

from contextlib import closing
import datetime as dt
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import desks, digest
from paper_fund.desk import accounting


class EvaluationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "desks"
        self.folder.mkdir()
        self.enterContext(patch.multiple(desks, HOME=self.root, DESKS=self.folder))
        self.now = dt.datetime(2026, 11, 29, 12, tzinfo=dt.timezone.utc)
        self.db = sqlite3.connect(self.root / "desk.sqlite")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE feed(key TEXT PRIMARY KEY, value TEXT)")
        self.fx(1.13)
        self.sources = {}
        for name in ("us", "fr"):
            path = self.root / name
            desks.demo.build(path)
            self.sources[name] = path / "lake.sqlite"
            with closing(sqlite3.connect(self.sources[name])) as db, db:
                if name == "fr":
                    db.execute("UPDATE bars SET code='CAC' WHERE code='SPY'")
                    db.execute(
                        "UPDATE series SET name='FR10Y.GBOND' WHERE name='US10Y.GBOND'"
                    )
                db.execute("DELETE FROM sessions WHERE date > '2026-11-27'")
            desks.write(
                self.folder / (name + ".json"),
                dict(
                    through="2026-11-27", first="2026-11-02", budget=100000, version=1
                ),
            )

    def fx(self, rate):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO feed VALUES ('snapshot',?)",
                (json.dumps(dict(fx=rate, fx_date="2026-11-27")),),
            )

    def test_reset_refresh_and_next_period(self):
        legacy = (self.folder / "us.json").read_bytes()
        start = desks.start_evaluation(self.sources, self.now)
        folder = self.folder / start["id"]
        self.assertEqual((self.folder / "us.json").read_bytes(), legacy)
        self.fx(1.2)
        for name in ("us", "fr"):
            book = desks.generate(name, self.sources)
            self.assertEqual(book["insights"]["navUSD"], 100000)
            self.assertEqual(
                book["capital"], round(100000 / (1.13 if name == "fr" else 1), 2)
            )
            self.assertEqual(book["index"], {"2026-11-27": 100})
            self.assertIsNotNone(book["insights"]["move"])
            self.assertEqual(
                [s["value"] for s in book["steps"] if s["value"] is not None],
                [book["capital"]],
            )
            with closing(sqlite3.connect(self.sources[name])) as db, db:
                db.executemany(
                    "INSERT INTO sessions VALUES (?)",
                    [("2026-11-30",), ("2026-12-01",)],
                )
            carry = []
            settle = accounting.settle

            def record(*args, **kwargs):
                fills, nav = settle(*args, **kwargs)
                carry.append(sum(r[-1] for r in nav["postings"] if r[0] == "interest"))
                return fills, nav

            with patch.object(accounting, "settle", record):
                current = desks.generate(name, self.sources)
            self.assertEqual(carry[:2], [0, 0])
            self.assertEqual(current["first"], book["first"])
            self.assertEqual(current["usdPerEuro"], book["usdPerEuro"])
            self.assertEqual(len(current["index"]), 3)
            self.assertNotEqual(current["insights"]["navUSD"], 100000)
            self.assertEqual(desks.start_evaluation(self.sources, self.now), start)
            self.assertEqual(desks.generate(name, self.sources), current)
        old = (folder / "fr.json").read_bytes()
        later = self.now + dt.timedelta(days=3)
        new = desks.start_evaluation(self.sources, later)
        self.assertNotEqual(new["id"], start["id"])
        self.assertEqual(new["usdPerEuro"], 1.2)
        self.assertEqual((folder / "fr.json").read_bytes(), old)
        for name in ("us", "fr"):
            self.assertEqual(
                desks.generate(name, self.sources)["insights"]["navUSD"], 100000
            )

    def test_failed_switch_and_old_digest(self):
        start = desks.start_evaluation(self.sources, self.now)
        digest.scheduled(self.root, now=self.now)
        ctx = SimpleNamespace(
            session="qa", db=self.db, path=self.root / "desk.sqlite", demo=False
        )
        old = digest.desk_cards(ctx)["cards"][0]["ref"]
        digest.desk_request(ctx, dict(op="decision", ref=old, value="follow"))
        later = self.now + dt.timedelta(days=1)
        with self.assertRaises(sqlite3.OperationalError):
            desks.start_evaluation(dict(self.sources, fr=self.root / "missing"), later)
        self.assertEqual(digest.active_evaluation(self.root), start)
        desks.start_evaluation(self.sources, later)
        current = digest.desk_cards(ctx)
        self.assertNotEqual(current["cards"][0]["ref"], old)
        self.assertEqual(current["states"][old]["decision"], "follow")
        self.assertEqual(
            {(x["area"], x["side"]) for x in current["cards"]},
            {(a, s) for a in ("fr", "us") for s in ("long", "short")},
        )

    def test_session_cutoff_by_venue(self):
        days = ["2026-11-27", "2026-11-30", "2026-12-01"]
        period = {"at": "2026-11-30T12:00:00+00:00"}
        self.assertEqual(desks.reference_close("fr", days, period), days[1])
        self.assertEqual(desks.reference_close("us", days, period), days[0])


if __name__ == "__main__":
    unittest.main()
