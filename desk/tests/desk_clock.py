"""Offline fixtures for the morning digest, sizing, observation cutoffs and local calendar."""

import datetime as dt
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "support")]
import digest, markets, desk_clock


class DeskClockTest(unittest.TestCase):
    def setUp(self):
        h = tempfile.TemporaryDirectory()
        self.addCleanup(h.cleanup)
        self.root = Path(h.name)
        desk = self.root / "desks"
        desk.mkdir()
        self.db = sqlite3.connect(self.root / "desk.sqlite")
        self.addCleanup(self.db.close)
        for name, src in (
            ("us", "quantcity-demo"),
            ("fr", "fr-demo"),
            ("shipping", "shipping-demo"),
        ):
            b = json.loads((ROOT / "ui" / (src + ".json")).read_text())
            if name == "shipping":
                b["through"] = b["sessions"][-1]["brief"]["sealed"]
            else:
                self.assertAlmostEqual(b["capital"] * b["usdPerEuro"], 100000, places=1)
                nav = [x["value"] for x in b["steps"] if x.get("value") is not None]
                self.assertEqual(len(nav), 60)
                self.assertEqual(nav[0], b["capital"])
            (desk / (name + ".json")).write_text(json.dumps(b))
        self.now = dt.datetime(2026, 12, 7, 9, 30, tzinfo=digest.ZONE_PARIS)

    def test_runs(self):
        for day in (
            "2026-12-28",
            "2027-03-19",
            "2027-06-11",
            "2027-10-29",
            "2027-11-08",
        ):
            begin = dt.datetime.fromisoformat(day + "T00:00:00+00:00")
            jobs = [
                j
                for m in range(0, 1440, 15)
                for j in desk_clock.due(begin + dt.timedelta(minutes=m))
            ]
            for job in ("fr", "us", "paris", "ny"):
                self.assertEqual(jobs.count(job), 1)
            self.assertEqual(jobs.count("shipping"), 24)
        self.assertNotIn("ny", desk_clock.due(self.now.replace(day=6, hour=15)))
        self.assertEqual(
            digest.scheduled(self.root, "ny", self.now)["through"], "outside schedule"
        )

    def test_deliver_once(self):
        for _ in range(3):
            digest.scheduled(self.root, "paris", self.now)
        messages = self.db.execute("SELECT id,body FROM sq_digests").fetchall()
        self.assertEqual(len(messages), 1)
        cards = json.loads(messages[0][1])["cards"]
        self.assertEqual(
            [x["area"] for x in cards], ["fr", "fr", "us", "us", "shipping"]
        )
        self.assertEqual([x["side"] for x in cards[:4]], ["long", "short"] * 2)
        self.assertTrue(cards[0]["picks"])
        c = SimpleNamespace(
            session="desk", db=self.db, path=self.root / "desk.sqlite", demo=False
        )
        x = cards[0]
        self.assertTrue(
            digest.desk_request(c, dict(op="decision", ref=x["ref"], value="follow"))[
                "ok"
            ]
        )
        self.assertEqual(digest.desk_cards(c)["states"][x["ref"]]["decision"], "follow")
        c.session = "another"
        self.assertFalse(digest.desk_cards(c)["states"])
        self.assertFalse(
            self.db.execute(
                "SELECT name FROM sqlite_master WHERE name='ot_messages'"
            ).fetchone()
        )
        digest.scheduled(self.root, "paris", self.now)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM sq_digests").fetchone()[0], 1
        )
        digest.scheduled(
            self.root, "ny", self.now.astimezone(digest.ZONE_NY).replace(hour=9)
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM sq_digests").fetchone()[0], 2
        )

    def test_later_closes(self):
        digest.scheduled(self.root, "paris", self.now)
        card = json.loads(self.db.execute("SELECT body FROM sq_digests").fetchone()[0])[
            "cards"
        ][0]
        pick = card["picks"][0]
        self.db.execute("CREATE TABLE series(symbol TEXT,bars TEXT)")
        self.db.execute(
            "INSERT INTO series VALUES(?,?)",
            (
                pick["symbol"],
                json.dumps(
                    [
                        dict(date="2026-12-" + day, close=pick["price"] * v, volume=100)
                        for day, v in (
                            ("04", 1.5),
                            ("07", 1.01),
                            ("08", 0.9),
                            ("09", 1.03),
                        )
                    ]
                ),
            ),
        )
        c = SimpleNamespace(session="desk", db=self.db, demo=False)
        with patch.object(
            digest, "regular_session", markets.regular_session, create=True
        ), patch.object(
            digest, "last_complete_day", return_value="2026-12-09", create=True
        ):
            digest.tracked_results(c, card)
        marks = pick["outcomes"]
        self.assertAlmostEqual(marks[0]["change"], 1)
        self.assertAlmostEqual(marks[1]["change"], 3)
        self.assertIsNone(marks[2])

    def test_stale(self):
        card = digest.insight_card(
            "us",
            json.loads((self.root / "desks/us.json").read_text()),
            self.now + dt.timedelta(days=10),
        )
        self.assertFalse(card["picks"])
        self.assertEqual(card["status"], "NO-GO")
        self.assertIn("out of date", " ".join(card["reasons"]))


if __name__ == "__main__":
    unittest.main()
