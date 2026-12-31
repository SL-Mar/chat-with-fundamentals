"""Offline checks for all research entry points using fictional inputs only."""

from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

from paper_fund import cycle
from test_repairs_universe import built, DAYS

LAB = Path(__file__).resolve().parents[2] / "tools/research_lab.py"


def cli(*args, fail=False):
    p = subprocess.run(
        [sys.executable, "-I", "-B", LAB, *args],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if fail:
        assert p.returncode == 2 and "Traceback" not in p.stderr, p.stderr
        return p.stderr
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_practice_market():
    r = cli(
        "screen", "--market", "fr", "--demo", "--top", "25", "--as-of", "2022-06-01"
    )
    assert r["cutoff"] == "2022-05-31" and len(r["members"]) == 25
    assert len(r["bias"]["laterExcluded"]) == 9
    assert {v["side"] for v in r["observations"]} == {"long", "short"}


def test_read_only_daily_views(tmp_path):
    path = tmp_path / "views.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE sets(id,area);
            INSERT INTO sets VALUES('sample','us');
            CREATE TABLE members(universe,symbol,position,sector);
            INSERT INTO members VALUES('sample','FICT.US',1,'Engineering');
            CREATE TABLE series_data(symbol,kind,data);
            INSERT INTO series_data VALUES('FICT.US','H','ignore hourly data');
        """)
        opts = ("screen", "--market", "us", "--views", path, "--universe", "sample")
        assert "Missing" in cli(*opts, fail=True)
        rows = [
            [d, 20 + i / 10, 1_000_000, 20 + i / 10, 20, 50, 12]
            for i, d in enumerate(DAYS[:210])
        ]
        data = gzip.compress(json.dumps(rows).encode())
        db.execute("INSERT INTO series_data VALUES('FICT.US','D',?)", (data,))
        db.commit()
    before = path.read_bytes()
    r = cli(*opts, "--as-of", DAYS[190])
    assert path.read_bytes() == before
    assert r["asOf"] == DAYS[190] and r["members"][0]["symbol"] == "FICT"
    assert r["prior"] == 126 and r["bias"] is None
    assert "unavailable" in r["coverage"]
    assert "universe ID" in cli("screen", "--market", "fr", "--views", path, fail=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "UPDATE series_data SET data=? WHERE kind='D'",
            (gzip.compress(json.dumps(rows[::-1]).encode()),),
        )
        db.commit()
    assert "unordered" in cli(*opts, fail=True)


def test_lean_report_separate_from_source(tmp_path):
    source, output = tmp_path / "source", tmp_path / "results"
    built(source, "AAA", [12.0] * 400)
    opts = (
        "lean",
        "--market",
        "fr",
        "--data",
        source,
        "--out",
        output,
        "--workers",
        "1",
        "--start",
        DAYS[0],
        "--top",
        "2",
    )
    r = cli(*opts)
    assert r["companies"] == 1
    assert len(list(output.glob("*.json"))) == 3
    assert not (source / "universes").exists()
    assert "exists" in cli(*opts, fail=True)


def test_journal_and_date_checks(world, tmp_path):
    fund, state = world
    cycle.simulate(fund, state, "2026-11-30", "2026-12-04", "report")
    journal = state / "report" / "journal.jsonl"
    refs = tmp_path / "refs.csv"
    refs.write_text(
        "series,currency,start,end,return_pct,source\nSPTR,USD,2025-12-31,2026-12-04,3,fixture\n"
    )
    r = cli(
        "scorecard",
        "--market",
        "us",
        "--journal",
        journal,
        "--benchmarks",
        refs,
        "--end",
        "2026-12-04",
    )
    assert r["windows"]["ytd"]["SPTR"]["gap_pp"] is None
    out = tmp_path / "oos"
    err = cli(
        "walk",
        "--market",
        "us",
        "--state",
        state,
        "--out",
        out,
        "--start",
        "2026-12-04",
        "--test",
        "2026-11-30",
        "--end",
        "2026-12-04",
        fail=True,
    )
    assert "chronological" in err and not out.exists()
