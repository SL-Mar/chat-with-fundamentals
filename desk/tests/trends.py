"""Technical rules and review ledger with synthetic daily series only."""

import sqlite3
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "support"))
import trends  # noqa: E402


def sample(count=60, direction=1):
    stamp = "2026-09-01"
    bars = []
    for i in range(count):
        p = 100 + direction * i * 0.25
        bars.append(
            dict(date=stamp, open=p, close=p, high=p + 1, low=p - 1, volume=100)
        )
        stamp = trends.following("us", stamp)
    return bars


def packet(bars):
    q = dict(ccy="USD", quality="", adjusted=True, source="Fixture")
    return dict(us=bars[-1]["date"], stocks={"TEST.US": dict(quote=q, bars=bars)})


def read(data, lake=None):
    return trends.trend_row("TEST.US", data, lake, "us", False)


class Trends(unittest.TestCase):
    def setUp(self):
        self.bars = sample()
        self.data = packet(self.bars)
        self.row = read(self.data)
        self.req = dict(
            op="pin_trend",
            area="us",
            symbol="TEST.US",
            side="long",
            stamp=self.row["stamp"],
            trigger=116,
            stop=110,
            trail=True,
            days=4,
            note="Watch yesterday's high.",
        )
        self.plan = trends.pin_trend(self.req, self.row)

    def test_prior_channel_volume_true_range_and_mirror(self):
        for d, side, setup in [(1, "long", "Breakout"), (-1, "short", "Breakdown")]:
            bars = sample(direction=d)
            f = read(packet(bars))["facts"]
            self.assertEqual(
                (f["side"], f["setup"], f["atr"]), (side, "Continuation", 2)
            )
            self.assertAlmostEqual(f["slope"], d * 1.25)
            price = bars[-2]["close"] + 4 * d
            bars[-1].update(
                open=price, close=price, low=price - 1, high=price + 1, volume=250
            )
            x = read(packet(bars))["facts"]
            self.assertEqual((x["setup"], x["volume"]), (setup, 2.5))
            self.assertEqual((x["low"], x["high"]), (f["low"], f["high"]))
            self.assertAlmostEqual(x["atr"], (13 * 2 + 5) / 14)
            if d > 0:
                bars[-1]["low"] = price - 8
                bars[-1]["close"] = x["high"]
            else:
                bars[-1]["high"] = price + 8
                bars[-1]["close"] = x["low"]
            self.assertEqual(read(packet(bars))["facts"]["setup"], "Retest")

    def test_pullback_and_mixed(self):
        self.bars[-1].update(close=113.40, low=113.20)
        self.assertEqual(read(self.data)["facts"]["setup"], "Pullback")
        self.bars[-1].update(close=111, low=110)
        self.assertIsNone(read(self.data)["facts"]["side"])

    def test_date_gaps_and_quality(self):
        for change in (
            lambda p: p.update(us=None),
            lambda p: p.update(us="2026-12-24"),
            lambda p: p["stocks"]["TEST.US"]["bars"].pop(-10),
            lambda p: p["stocks"]["TEST.US"]["bars"][-6].update(volume=0),
            lambda p: p["stocks"]["TEST.US"]["quote"].update(quality="Check split"),
            lambda p: p["stocks"]["TEST.US"]["bars"][-4].update(high=1),
            lambda p: p["stocks"]["TEST.US"]["bars"][-2].update(close=60, low=59),
        ):
            data = packet(sample())
            change(data)
            self.assertIn("problem", read(data))
        self.assertIn("problem", read(packet(sample(49))))
        self.assertNotIn("problem", read(packet(sample(50))))

    def test_lake_source_never_splices_or_skips_flags(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(
            "CREATE TABLE bars(code,date,open,high,low,close,volume,flag); CREATE TABLE splits(code,date);"
        )
        bars = sample(61)
        self.data["us"] = bars[-1]["date"]
        for b in bars:
            db.execute(
                "INSERT INTO bars VALUES('TEST',:date,:open,:high,:low,:close,:volume,NULL)",
                b,
            )
        row = read(self.data, db)
        self.assertEqual(
            (row["source"], row["adjusted"]), ("Local price archive", False)
        )
        self.assertEqual(
            trends.review_path(self.plan, row)["state"], "Check price history"
        )
        db.execute("UPDATE bars SET flag='halted' WHERE date=?", (bars[-10]["date"],))
        self.assertIn("problem", read(self.data, db))
        db.execute("UPDATE bars SET flag=NULL")
        db.execute("INSERT INTO splits VALUES ('TEST',?)", (bars[-3]["date"],))
        self.assertIn("Split", read(self.data, db)["problem"])

    def test_strict_confirmation_close_only_and_horizon(self):
        def replay(prices, **kw):
            bars = sample(60 + len(prices))
            for b, p in zip(bars[60:], prices):
                b.update(close=p, open=p, high=121, low=108)
            return trends.review_path(dict(self.plan, **kw), read(packet(bars)))

        self.assertEqual(replay([116, 115])["state"], "Watching")
        self.assertEqual(replay([110, 117])["state"], "Invalidated")
        self.assertEqual(replay([117, 115])["state"], "Confirmed")
        self.assertEqual(replay([116, 116, 117], days=2)["state"], "Expired")
        result = replay([115, 117, 110], days=2)
        self.assertEqual(result["state"], "Review due")
        self.assertEqual(len(result["path"]), 2)
        self.assertEqual(result["path"][-1]["state"], "Confirmed")
        self.assertEqual(
            replay([116, 114, 110], side="short", trigger=114, stop=117)["state"],
            "Confirmed",
        )
        self.assertEqual(
            replay([117, 110], side="short", trigger=114, stop=117)["state"],
            "Invalidated",
        )

    def test_trailing_applies_next_session_and_never_loosens(self):
        for side, sign in [("long", 1), ("short", -1)]:
            p = self.row["price"]
            plan = dict(self.plan, side=side, trigger=p + sign, stop=p - 6 * sign)
            bars = sample(64)
            for b, delta in zip(bars[60:], [2, 1, 3, -2]):
                close = p + sign * delta
                b.update(open=close, close=close, high=close + 1, low=close - 1)
            bars[61].update(low=p - 5, high=p + 5)
            path = trends.review_path(plan, read(packet(bars)))
            self.assertEqual(path["state"], "Invalidated")
            levels = [m["level"] for m in path["path"]]
            self.assertEqual(levels[0], plan["stop"])
            self.assertTrue(sign * (levels[1] - levels[0]) > 0)
            self.assertEqual(levels[1:], [levels[1]] * 3)
            self.assertEqual(
                trends.review_path(dict(plan, trail=False), read(packet(bars)))[
                    "state"
                ],
                "Review due",
            )

    def test_invalid_or_stale_edits(self):
        for bad in (
            dict(side="either"),
            dict(days=True),
            dict(days=6),
            dict(days=1),
            dict(trail="no"),
            dict(note=" "),
            dict(note="x" * 401),
            dict(stop=115),
            dict(trigger=113),
            dict(trigger=float("nan")),
            dict(stop=True),
        ):
            with self.assertRaises(ValueError):
                trends.pin_trend(dict(self.req, **bad), self.row)
        self.bars[-2]["low"] -= 1
        with self.assertRaises(ValueError):
            trends.pin_trend(self.req, read(self.data))
        self.assertEqual(
            trends.review_path(self.plan, read(self.data))["state"],
            "Check price history",
        )

    def test_calendar_and_missing_observation(self):
        seed = dict(self.row, date="2026-12-24")
        for area, expected in [("us", "2026-12-28"), ("fr", "2026-12-28")]:
            plan = trends.pin_trend(dict(self.req, area=area), seed)
            self.assertEqual(plan["dates"][0], expected)
        row = read(packet(sample(65)))
        row["bars"].pop(60)
        self.assertEqual(
            trends.review_path(self.plan, row)["state"], "Check price history"
        )

    def test_session_bound_journal_and_benchmark_alignment(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.data["stocks"]["SPY.US"] = packet(sample(direction=-1))["stocks"][
            "TEST.US"
        ]
        c = SimpleNamespace(
            db=db,
            area="us",
            session="one",
            demo=False,
            desk_rows=[],
            market_data=lambda: dict(rows=[]),
            tool=lambda *a, **k: self.data,
        )
        c.path = ROOT / "local" / "checks" / "synthetic" / "desk.sqlite"
        call = trends.trend_request
        get = dict(op="trends", area="us", symbol="TEST.US")
        facts = call(c, get)["rows"][0]["facts"]
        self.assertGreater(facts["relative"], facts["move"])
        self.data["stocks"]["SPY.US"]["bars"].pop(-3)
        self.assertNotIn("relative", call(c, get)["rows"][0]["facts"])
        call(c, self.req)
        with self.assertRaises(ValueError):
            call(c, self.req)
        plan = call(c, get)["rows"][0]["plan"]
        finish = dict(get, op="archive_trend", id=plan["id"])
        c.session = "two"
        self.assertNotIn("plan", call(c, get)["rows"][0])
        for bad in (finish, dict(get, area="fr"), dict(get, symbol="TICK.PA")):
            with self.assertRaises(ValueError):
                call(c, bad)
        c.session = "one"
        call(c, finish)
        with self.assertRaises(ValueError):
            call(c, finish)
        self.assertEqual(call(c, get)["history"][0]["plan"]["note"], self.req["note"])
        call(c, self.req)
        self.assertNotEqual(call(c, get)["rows"][0]["plan"]["id"], plan["id"])


if __name__ == "__main__":
    unittest.main()
