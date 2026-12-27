"""Offline contracts for the Paris capture and the independent price archive."""

from pathlib import Path
from types import SimpleNamespace
import datetime as dt
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "support"), str(ROOT / "tools")]
import markets
import paris

NOW = dt.datetime(2026, 12, 15, 9, 30, 12, tzinfo=markets.PARIS)
SYM = "TEST.PA"


def minute_data(key, sym):
    start = NOW.replace(minute=0, second=0)
    return [
        dict(
            s=sym,
            i="1m",
            t=int((start + dt.timedelta(minutes=i)).timestamp() * 1000),
            o=100,
            c=100 + (i + 1) * (0.04 if sym == SYM else 0.01),
            v=100,
        )
        for i in range(30)
    ]


def quote(day, n):
    return dict(
        date=f"2026-12-{day:02d}",
        open=n,
        high=n + 1,
        low=n - 1,
        close=n,
        volume=200,
        adjusted_close=n,
    )


class MarketTests(unittest.TestCase):
    def setUp(self):
        h = tempfile.TemporaryDirectory()
        self.addCleanup(h.cleanup)
        self.root = Path(h.name)
        self.cmd = [str(ROOT.parent / "target/release/chat-with-fundamentals"), "--session", "desk"]
        safe = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("OPENTRADE_", "SLMAR_QUANT_", "EODHD_", "OPENROUTER_"))
        }
        safe.update(SLMAR_QUANT_HOME=h.name, SLMAR_QUANT_NO_AI="1")
        env = patch.dict(os.environ, safe, clear=True)
        env.start()
        self.addCleanup(env.stop)
        subprocess.run(self.cmd + ["cost"], check=True, capture_output=True)
        path = self.root / "research" / "desk.sqlite"
        self.db = db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.executescript(
            """CREATE TABLE IF NOT EXISTS ot_threads(id INTEGER PRIMARY KEY,session TEXT);
            CREATE TABLE IF NOT EXISTS ot_messages(id INTEGER PRIMARY KEY,thread INTEGER,at TEXT,body TEXT);
            CREATE TABLE IF NOT EXISTS ot_source_usage(at TEXT,service TEXT,cost REAL);"""
        )
        markets.quant_tables(db)
        self.desk = SimpleNamespace(
            cmd=self.cmd, session="desk", db=db, demo=False, path=path
        )
        self.bars = [quote(14, 100), quote(15, 102)]
        tmp = self.root / "prices.json"
        tmp.write_text(json.dumps(self.bars))
        subprocess.run(
            self.cmd + ["import", SYM, "EUR", str(tmp)], check=True, capture_output=True
        )
        with db:
            db.execute(
                """UPDATE instruments SET stats=json_set(stats,'$.fundDate','2026-10-19',
              '$.fund',json('{"earnings_growth":0.1}'),'$.name','Test asset') WHERE symbol=?""",
                (SYM,),
            )
            db.execute(
                """UPDATE company_data SET body='[{"year":2024}]' WHERE symbol=?""",
                (SYM,),
            )

    def test_monthly_signals(self):
        def candle(i):
            return dict(
                date=(dt.date(2025 + i // 12, 1 + i % 12, 21)).isoformat(),
                volume=1,
                close=50,
                adjusted_close=100 + i,
            )

        data = [candle(i) for i in range(14)]
        reference = markets.monthly_signals(data)
        self.assertAlmostEqual(reference["momentum"], 11)
        self.assertAlmostEqual(reference["reversal"], -100 / 111)
        self.assertEqual(reference["through"], "2026-01-21")
        data[-1]["adjusted_close"] = 1
        self.assertEqual(reference, markets.monthly_signals(data))
        self.assertIsNone(markets.monthly_signals(data[:7] + data[8:]))

    def test_daily_refresh(self):
        req = dict(symbols=[SYM, SYM], confirmed=True)
        with patch.object(
            markets, "credential", return_value="fixture", create=True
        ), patch.object(markets, "fetch", create=True) as feed, patch.object(
            markets, "RequestError", ValueError, create=True
        ):
            for bad in [
                {"symbols": [SYM]},
                dict(symbols=["bad/url"], confirmed=True),
                dict(symbols=[SYM] * 13, confirmed=True),
            ]:
                with self.assertRaises(ValueError):
                    markets.refresh_prices(self.desk, bad)
            self.desk.demo = True
            with self.assertRaises(ValueError):
                markets.refresh_prices(self.desk, req)
            self.desk.demo = False
            feed.assert_not_called()
            rows = self.bars + [quote(16, 105)]
            feed.return_value = json.dumps(rows)
            self.assertEqual(
                markets.refresh_prices(self.desk, req), dict(updated=[SYM], missing=[])
            )
            feed.assert_called_once()
            for bad in [
                self.bars,
                rows[1:],
                rows + [quote(16, 108)],
                rows + [dict(quote(17, 99), low=101)],
                rows + [dict(quote(17, 99), date="2999-01-01")],
            ]:
                feed.return_value = json.dumps(bad)
                self.assertEqual(
                    markets.refresh_prices(self.desk, req)["missing"], [SYM]
                )
            self.assertEqual(
                self.db.execute("SELECT COUNT(*) FROM ot_source_usage").fetchone()[0], 6
            )
            item, annual = self.db.execute(
                "SELECT stats,body FROM instruments JOIN company_data USING(symbol)"
            ).fetchone()
            q = json.loads(item)
            self.assertEqual(
                (q["date"], q["source"], q["name"]),
                ("2026-12-16", "EODHD daily", "Test asset"),
            )
            self.assertEqual(
                (q["fundDate"], q["fund"]["earnings_growth"]), ("2026-10-19", 0.1)
            )
            self.assertEqual(json.loads(annual), [{"year": 2024}])
            self.assertEqual(
                self.db.execute("pragma integrity_check").fetchone()[0], "ok"
            )

    def test_closing_job(self):
        config = dict(closing_symbols=[SYM])
        with patch.object(
            paris.sources, "credential", return_value="fixture"
        ), patch.object(
            paris.sources, "fetch", return_value=json.dumps(self.bars)
        ) as feed:
            with self.assertRaises(ValueError):
                paris.closing_prices(self.db, config, NOW)
            feed.assert_not_called()
            self.assertEqual(
                paris.closing_prices(self.db, config, NOW.replace(hour=23))["updated"],
                [SYM],
            )
            with self.assertRaises(ValueError):
                paris.closing_prices(self.db, config, NOW.replace(hour=23))
            feed.assert_called_once()

    def test_capture(self):
        inputs = dict(
            symbols=[SYM],
            benchmark="BM.PA",
            earnings={SYM: "2027-01-15"},
            usual_volume={SYM: 1400},
        )
        with patch.object(
            paris, "minute_history", side_effect=minute_data
        ) as hist, patch.object(paris, "spreads", return_value={SYM: 12}):
            for at in [
                NOW.replace(minute=29),
                NOW.replace(minute=36),
                NOW.replace(day=19),
            ]:
                with self.assertRaises(ValueError):
                    paris.collect(self.db, inputs, "fixture", at)
            with self.assertRaises(ValueError):
                paris.collect(
                    self.db, dict(inputs, closed=["2026-12-15"]), "fixture", NOW
                )
            hist.assert_not_called()
            event = paris.collect(self.db, inputs, "fixture", NOW)
            with self.assertRaises(ValueError):
                paris.collect(self.db, inputs, "fixture", NOW)
            self.assertEqual(hist.call_count, 2)
            self.assertEqual(
                self.db.execute("SELECT COUNT(*) FROM ot_source_usage").fetchone()[0], 3
            )
        review = markets.opening_review(event)
        self.assertEqual(review["accepted"], [SYM])
        self.assertEqual(review["rows"][0]["growth"], 10)
        for warning in [
            dict(earnings_growth_pct=None),
            dict(spread_bps=21),
            dict(earnings_days=5),
        ]:
            flagged = dict(event, rows=[dict(event["rows"][0], **warning)])
            self.assertEqual(markets.opening_review(flagged)["accepted"], [])
        source = self.root / "opening.json"
        source.write_text(json.dumps(event))

        def record(at):
            return markets.store_opening(self.db, "desk", self.root, at)

        self.assertFalse(record(NOW.replace(minute=29)))
        self.assertFalse(record(NOW.replace(minute=36)))
        self.assertTrue(record(NOW))
        self.assertFalse(record(NOW))
        first = markets.review_calls(self.desk, NOW)[0]
        self.assertEqual(first["marks"], [None] * 3)
        after = markets.review_calls(self.desk, NOW.replace(hour=18))[0]
        self.assertAlmostEqual(after["marks"][0]["change"], 100 * (102 / 101.2 - 1))
        self.assertIsNone(after["marks"][1])
        source.write_text(json.dumps(dict(event, asof="2026-12-15T09:30:00")))
        with self.assertRaises(ValueError):
            record(NOW)

    def test_incomplete_bars(self):
        data = minute_data("fixture", SYM)
        for bad in [
            data[:-1],
            data[:12] + data[13:],
            data + [data[-1]],
            data[1:] + [dict(data[0], v=-1)],
            data[1:] + [dict(data[0], t=data[0]["t"] + 1)],
        ]:
            with self.assertRaises(ValueError):
                paris.opening_bars(SYM, bad, NOW.date())

    def test_as_of_close(self):
        with self.db:
            self.db.execute("INSERT INTO ot_threads VALUES(1,'desk')")
            self.db.execute("INSERT INTO ot_threads VALUES(2,'other')")
            for i, (thread, hour) in enumerate([(1, 10), (1, 18), (2, 9)], 1):
                body = dict(
                    scan=True, quotes=[dict(symbol=SYM, price=100, date="2026-12-14")]
                )
                self.db.execute(
                    "INSERT INTO ot_messages VALUES(?,?,?,?)",
                    (i, thread, NOW.replace(hour=hour).isoformat(), json.dumps(body)),
                )
        later = markets.review_calls(self.desk, NOW.replace(day=16, hour=20))
        self.assertEqual(len(later), 2)
        self.assertEqual(later[0]["marks"][0], None)
        self.assertAlmostEqual(later[1]["marks"][0]["change"], 2)
        self.assertEqual(
            markets.last_complete_day("TEST.US", NOW.replace(hour=18)), "2026-12-14"
        )


if __name__ == "__main__":
    unittest.main()
