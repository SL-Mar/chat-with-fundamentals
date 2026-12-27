"""Run both local market clocks against fake HTTP and quote transports."""

import datetime as dt
import sqlite3, json, sys, tempfile, unittest, urllib.parse
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "engines")]
import desk_clock, digest, market_test, baskets


class OpeningRun(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.d = self.root / "desks"
        self.d.mkdir()
        self.db = sqlite3.connect(self.root / "desk.sqlite")
        self.addCleanup(self.db.close)
        self.db.executescript("""
        CREATE TABLE ot_sources(service,query,at,body,PRIMARY KEY(service,query));
        CREATE TABLE ot_source_usage(at,service,cost);
        CREATE TABLE series(symbol,bars);
        """)
        self.day = "2026-12-28"
        self.plan = {"date": self.day, "quotes": True, "max_tickers": 6}
        path = self.d / "market-test.json"
        path.write_text(json.dumps(self.plan))
        path.chmod(0o600)
        self.n = 0
        self.sockets = 0
        self.wide = False
        self.missing = False
        self.price = {}
        self.time = dt.datetime.fromisoformat(self.day + "T08:30:45+00:00")

    def book(self, area, negative):
        data = json.loads(
            (
                ROOT
                / "ui"
                / ("fr-demo.json" if area == "fr" else "quantcity-demo.json")
            ).read_text()
        )
        data["through"] = "2026-12-24"
        info = data["insights"]
        info.update(
            week=-1 if negative else 1, verdict="pass", brake=None, benchmarkClose=100
        )
        self.price[digest.BENCHMARK_NEWS[area]] = 99 if negative else 101
        for p in info["picks"] + info["shorts"]:
            self.price[p["symbol"]] = p["price"]
            if p in info["shorts"]:
                p["weekMove"] = -1
        (self.d / (area + ".json")).write_text(json.dumps(data))

    def http(self, url, timeout):
        self.n += 1
        args = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if "symbols" in args:
            return json.dumps(
                dict(
                    earnings=[
                        dict(code=s, report_date="2027-02-25")
                        for s in args["symbols"][0].split(",")
                    ]
                )
            )
        return json.dumps(
            [dict(date=self.time.isoformat(), title="Synthetic business report")]
        )

    def quote(self, area, key):
        self.sockets += 1
        items = [json.dumps(dict(status_code=200))]

        def send(msg):
            names = json.loads(msg)["symbols"].split(",")
            self.assertEqual(len(names), 11)
            for i, name in enumerate(names):
                if i == 0 and self.missing:
                    continue
                price = self.price[name + ".US" if area == "us" else name]
                items.append(
                    json.dumps(
                        dict(
                            s=name,
                            t=self.time.timestamp() * 1000,
                            bp=price,
                            ap=price * (1.01 if self.wide else 1.0001),
                        )
                    )
                )

        return SimpleNamespace(
            send=send,
            recv=lambda: items.pop(0),
            close=lambda: None,
            settimeout=lambda _: None,
        )

    def publish(self, slot):
        def run(db, cards):
            market_test.run_once(
                db,
                cards,
                self.plan,
                clock=lambda: self.time,
                provider=SimpleNamespace(credential=lambda: "fake", fetch=self.http),
                connection=self.quote,
            )

        for _ in range(2):
            digest.scheduled(
                self.root, slot, self.time, session_refresh=run, clock=lambda: self.time
            )
        saved = self.db.execute(
            "SELECT body FROM sq_digests WHERE id=?", (self.day + "-" + slot,)
        ).fetchall()
        self.assertEqual(len(saved), 1)
        return json.loads(saved[0][0])["cards"]

    def test_hours_and_cap(self):
        self.book("fr", False)
        self.assertEqual(market_test.read_plan(self.d, "paris", self.time), self.plan)
        self.assertIsNone(market_test.read_plan(self.d, "ny", self.time))
        self.assertIsNone(
            market_test.read_plan(self.d, "paris", self.time + dt.timedelta(days=1))
        )
        long, short = self.publish("paris")
        self.assertEqual((self.n, self.sockets), (9, 1))
        self.assertEqual((long["status"], short["status"]), ("GO", "NO-GO"))
        self.assertIn("quoteAt", long)
        self.assertTrue(short["missingCoverage"])
        self.assertEqual(len(short["picks"]), 5)
        self.assertEqual(len(long["picks"]), 5)
        self.assertTrue(long["picks"][0]["price"] > long["picks"][0]["priorPrice"])

    def test_short_returns(self):
        self.time += dt.timedelta(hours=6)
        self.book("us", True)
        self.plan["max_tickers"] = 10
        long, short = self.publish("ny")
        self.assertEqual((self.n, self.sockets), (13, 1))
        self.assertEqual((long["status"], short["status"]), ("NO-GO", "GO"))
        for p in short["picks"]:
            bars = [
                dict(date=date, volume=100, close=p["price"] * 0.96)
                for date in (
                    self.day,
                    "2026-12-29",
                    "2026-12-30",
                    "2026-12-31",
                    "2027-01-04",
                )
            ]
            self.db.execute(
                "INSERT INTO series VALUES(?,?)", (p["symbol"], json.dumps(bars))
            )
        with patch.object(digest, "last_complete_day", return_value="2027-01-04"):
            digest.grade_published(self.db, "us")
        saved = json.loads(
            self.db.execute(
                "SELECT body FROM sq_outcomes WHERE ref=?", (short["ref"],)
            ).fetchone()[0]
        )
        self.assertEqual(saved["outcome"], "Validated")
        self.assertIn("+4.00%", saved["result"])

    def test_missing_quote(self):
        self.book("fr", False)
        self.missing = True
        long, short = self.publish("paris")
        self.assertEqual(long["status"], "NO-GO")
        self.assertIn("Missing opening quotes", long["reasons"])

    def test_wide_quotes(self):
        self.book("fr", False)
        self.wide = True
        long, short = self.publish("paris")
        self.assertEqual(long["status"], "NO-GO")
        self.assertIn("20 bps", long["action"])

    def test_liquidity(self):
        clean = [(100, 200000, None)] * 20
        self.assertEqual(baskets.liquidity(clean, 5)["shareLimit"], 200)
        for rows in (
            clean[:-1],
            clean[:-1] + [(100, 1, None)],
            [(6, 50000, None)] * 20,
            clean[:-1] + [(100, 200000, "jump")],
        ):
            self.assertIsNone(baskets.liquidity(rows, 5))


if __name__ == "__main__":
    unittest.main()
