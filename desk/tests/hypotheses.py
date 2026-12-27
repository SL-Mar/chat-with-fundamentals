"""Prospective shipping tests and automatic equity calls. No network or broker."""

import datetime as dt
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "support"))
import digest, markets

NOW = dt.datetime(2026, 12, 7, 9, 30, tzinfo=dt.timezone.utc)


def observation(sealed, base, end, g=-2, d=3):
    return {
        "brief": dict(
            sealed=sealed,
            metrics=[
                dict(
                    label=name + " Strait",
                    value=125,
                    source="PortWatch",
                    unit="tankers / 7d",
                    base=base,
                    end=end,
                    change=change,
                )
                for name, change in [("Gibraltar", g), ("Dover", d)]
            ],
        )
    }


class Hypotheses(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        digest.digest_tables(self.db)
        self.book = dict(
            sessions=[
                observation("2026-12-07T08:00:00+00:00", "2026-11-29", "2026-12-06")
            ]
        )

    def test_wait_then_freeze(self):
        first = digest.shipping_test(self.db, self.book, NOW)
        self.assertEqual((first["base"], first["due"]), ("2026-12-13", "2026-12-20"))
        self.book["sessions"].append(
            observation("2026-12-15T12:00:00+00:00", "2026-12-06", "2026-12-13")
        )
        now = NOW + dt.timedelta(days=15)
        self.assertEqual(first, digest.shipping_test(self.db, self.book, now))
        new = observation("2026-12-21T12:00:00+00:00", "2026-12-13", "2026-12-20")
        self.book["sessions"].append(new)
        self.assertEqual(first, digest.shipping_test(self.db, self.book, NOW))
        verdict = digest.shipping_test(self.db, self.book, now)
        self.assertEqual(verdict["state"], "Promoted")
        new["brief"]["metrics"][1]["change"] = -20
        self.assertEqual(verdict, digest.shipping_test(self.db, self.book, now))
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM sq_shipping_tests").fetchone()[0], 1
        )

    def test_invalidated_or_incomplete(self):
        h = digest.shipping_test(self.db, self.book, NOW)
        now = NOW + dt.timedelta(days=15)
        for change in (0, -1):
            b = observation(
                "2026-12-21T12:00:00+00:00", "2026-12-13", "2026-12-20", d=change
            )["brief"]
            self.assertEqual(digest.settle_shipping(h, b, now)["state"], "Invalidated")
            b["metrics"][0]["source"] = "another"
            self.assertEqual(digest.settle_shipping(h, b, now), h)
            b["metrics"].pop()
            self.assertEqual(digest.settle_shipping(h, b, now), h)

    def test_calendar_veto(self):
        def window(area, day):
            return digest.policy_window(area, dt.date.fromisoformat(day))

        for area in ("us", "fr"):
            self.assertFalse(window(area, "2027-01-20")[1])
            self.assertIn("Fed decision on 2027-01-27", window(area, "2027-01-21")[1])
            self.assertIn("Fed decision on 2027-01-27", window(area, "2027-01-27")[1])
            self.assertFalse(window(area, "2027-01-28")[1])
            self.assertTrue(window(area, "2027-09-30")[1])
            self.assertTrue(window(area, "2028-01-03")[1])
        self.assertIn("ECB decision on 2027-02-04", window("fr", "2027-02-01")[1])
        self.assertFalse(window("us", "2027-02-01")[1])
        self.assertIn("Market closed", window("us", "2026-12-25")[1])
        self.assertEqual(window("us", "2026-12-24")[0], dt.date(2026, 12, 31))

    def test_bear_veto(self):
        book = json.loads((ROOT / "ui/quantcity-demo.json").read_text())
        book["insights"].update(move=0.2, week=1.5)
        now = NOW.replace(day=15, hour=14)
        book["through"] = "2026-12-14"

        def call():
            return digest.insight_card("us", book, now, db=self.db)

        self.assertEqual(call()["status"], "NO-GO")
        self.db.executescript(
            "CREATE TABLE ot_sources(service,query,at,body);CREATE TABLE catalysts(symbol,at,body)"
        )
        at = now.isoformat()
        news = json.dumps(
            dict(news=[dict(date=at, title="Quarterly release published")])
        )
        for symbol in ["general", "SPY.US"] + [p["symbol"] for p in call()["picks"]]:
            self.db.execute(
                "INSERT INTO ot_sources VALUES('EODHD headlines',?,?,?)",
                (symbol, now.timestamp(), news),
            )
            self.db.execute(
                "INSERT INTO catalysts VALUES(?,?,?)",
                (symbol, at, json.dumps({"earnings": "2027-01-03"})),
            )
        self.assertEqual(call()["status"], "GO")
        picks = call()["picks"]
        last = picks[-1]["symbol"]
        self.db.execute(
            "UPDATE catalysts SET body=? WHERE symbol=?",
            (json.dumps({"earnings": "2026-12-21"}), last),
        )
        self.assertEqual(call()["status"], "NO-GO")
        self.assertIn(last, call()["reasons"][0])
        self.db.execute(
            "UPDATE catalysts SET body=? WHERE symbol=?",
            (json.dumps({"earnings": "2026-12-22"}), last),
        )
        self.assertEqual(call()["status"], "GO")
        for symbol in ["SPY.US", last]:
            self.db.execute("UPDATE ot_sources SET at=0 WHERE query=?", (symbol,))
            self.assertEqual(call()["status"], "NO-GO")
            self.db.execute(
                "UPDATE ot_sources SET at=? WHERE query=?", (now.timestamp(), symbol)
            )
        book["insights"]["week"] = 0
        self.assertEqual(call()["status"], "NO-GO")
        book["insights"]["week"] = 1.5
        book["insights"]["move"] = -0.1
        self.assertEqual(call()["status"], "NO-GO")
        book["insights"]["move"] = 0.3
        self.db.execute(
            "UPDATE ot_sources SET body=? WHERE query='general'",
            (
                json.dumps(
                    dict(news=[dict(date=at, title="Profit warning and downgrade")])
                ),
            ),
        )
        self.assertEqual(call()["status"], "NO-GO")
        self.assertIn("downgrade", call()["reasons"][0])

    def test_refresh(self):
        from risk_feed import refresh_risk
        from urllib.parse import urlparse, parse_qs

        self.db.executescript("""
        CREATE TABLE ot_source_usage(at,service,cost);
        CREATE TABLE ot_sources(service,query,at,body,PRIMARY KEY(service,query));
        """)
        today = dt.datetime.now(dt.timezone.utc)
        stocks = ["A.US", "B.US", "C.US"]
        card = dict(
            area="us",
            sessionDay=today.date().isoformat(),
            picks=[dict(symbol=s) for s in stocks],
        )
        calls = []

        def read(url, timeout):
            calls.append(urlparse(url).path)
            args = parse_qs(urlparse(url).query)
            if args.get("symbols"):
                self.assertEqual(args["symbols"][0], ",".join(stocks))
                return json.dumps(
                    dict(
                        earnings=[
                            dict(
                                code=s,
                                report_date=str(today.date() + dt.timedelta(days=30)),
                            )
                            for s in stocks
                        ]
                    )
                )
            return json.dumps([dict(title="Market roundup", date=today.isoformat())])

        provider = SimpleNamespace(credential=lambda: "demo", fetch=read)
        with self.assertRaises(ValueError):
            refresh_risk(self.db, card, provider=provider)
        with self.assertRaises(ValueError):
            refresh_risk(
                self.db, dict(card, sample=True), confirmed=True, provider=provider
            )
        self.assertFalse(calls)
        for _ in range(2):
            refresh_risk(
                self.db, card, provider=provider, confirmed=True, scheduled=True
            )
        self.assertEqual(len(calls), 6)
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM ot_source_usage").fetchone()[0], 6
        )

        def flags():
            return digest.catalyst_check(
                self.db,
                card["picks"],
                dt.datetime.now(dt.timezone.utc),
                "SPY.US",
                today.date() + dt.timedelta(days=6),
            )[0]

        self.assertFalse(flags())

        def offline(*args, **kwargs):
            raise OSError("test")

        provider.fetch = offline
        refresh_risk(self.db, card, provider=provider, confirmed=True)
        self.assertIn("Unverified coverage", flags()[0])
        self.assertIn("SPY.US news", flags()[0])
        self.assertIn("C.US earnings date", flags()[0])

    def test_local_then_fallback(self):
        from artifacts import discuss_locally

        for enabled, offline, ready, evidence, expected in [
            (True, False, True, True, 0),
            (False, True, True, True, 0),
            (True, True, False, True, 0),
            (True, True, True, False, 0),
            (True, True, True, True, 1),
        ]:
            reviews = []
            c = SimpleNamespace(
                deepseek=enabled,
                router_ready=lambda: ready,
                review_evidence=lambda a: {"verified": True} if evidence else {},
                review=lambda packet, answer: reviews.append(packet),
            )

            def local(prompt, answer):
                self.assertFalse(c.deepseek)
                self.assertFalse(c.model_down)
                c.ollama_offline = offline

            discuss_locally(c, local, "private", {})
            self.assertEqual(c.deepseek, enabled)
            self.assertEqual(len(reviews), expected)
            self.assertNotIn("private", repr(reviews))
            offline = False
            discuss_locally(c, local, "next", {})
            self.assertEqual(len(reviews), expected)

    def test_score_counterfactual(self):
        book = json.loads((ROOT / "ui/quantcity-demo.json").read_text())
        card = digest.insight_card("us", book, NOW, db=self.db)
        self.assertEqual(card["status"], "NO-GO")
        self.assertIn("Fed decision on 2026-12-09", card["action"])
        self.db.execute(
            "INSERT INTO sq_digests VALUES(?,?,?)",
            ("2026-12-07-ny", NOW.isoformat(), json.dumps(dict(cards=[card]))),
        )
        self.db.execute("CREATE TABLE series(symbol,bars)")
        c = SimpleNamespace(session="qa", db=self.db, demo=False)
        with patch.object(
            digest, "regular_session", markets.regular_session, create=True
        ), patch.object(
            digest, "last_complete_day", return_value="2026-12-11", create=True
        ):
            for p in card["picks"]:
                digest.tracked_results(c, card)
                self.assertNotIn("outcome", card)
                bars = [
                    dict(date="2026-12-%02d" % day, volume=100, close=p["price"] * 1.03)
                    for day in range(7, 12)
                ]
                self.db.execute(
                    "INSERT INTO series VALUES(?,?)", (p["symbol"], json.dumps(bars))
                )
            digest.grade_published(self.db, "us")
            self.assertEqual(
                self.db.execute("SELECT decision,outcome FROM sq_outcomes").fetchall(),
                [("NO-GO", "Validated")],
            )
            self.db.execute("UPDATE series SET bars='[]'")
            digest.tracked_results(c, card)
            self.assertEqual(card["outcome"], "Validated")
            self.assertIn("+3.00%", card["result"])
            self.assertEqual(card["status"], "NO-GO")
            preview = digest.insight_card("us", book, NOW, db=self.db)
            preview["picks"][0]["price"] += 1
            digest.tracked_results(c, preview)
            self.assertNotIn("published", preview)
            self.assertNotIn("outcome", preview)


if __name__ == "__main__":
    unittest.main()
