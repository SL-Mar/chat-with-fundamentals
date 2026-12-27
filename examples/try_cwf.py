"""Build a temporary tutorial workspace with generated, fictional numbers."""

import datetime as dt
import json
import gzip
import math
import os
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile


root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "desk/engines/paper_fund"))
from sessions import trading


def fixture(folder, exe, env):
    env.update(CWF_NO_MODEL="1", CWF_HOME=str(folder), SLMAR_QUANT_HOME=str(folder))
    packet = json.loads(
        subprocess.check_output(
            [exe, "--session", "desk", "action"],
            input=b'{"op":"trend_bars","symbols":[]}',
            env=env,
        )
    )
    private = folder / "research"
    (private / "desk.sqlite").chmod(0o600)
    config = {}
    for area in ("us", "fr"):
        path = folder / (area + ".sqlite")
        config[area] = str(path)
        with sqlite3.connect(path) as db:
            db.executescript("""
            CREATE TABLE sessions(date TEXT PRIMARY KEY);
            CREATE TABLE series(name TEXT,date TEXT,value REAL);
            CREATE TABLE universe(month TEXT,code TEXT,rank INTEGER);
            CREATE TABLE sector(code TEXT,sector TEXT);
            CREATE TABLE bars(code TEXT,date TEXT,close REAL,volume INTEGER,open REAL,high REAL,low REAL,flag TEXT, PRIMARY KEY(code,date));
            CREATE TABLE splits(code TEXT,date TEXT,ratio REAL);
            CREATE TABLE dividends(code TEXT,date TEXT,amount REAL);""")
            end = dt.date.fromisoformat(packet[area])
            dates = []
            while len(dates) < 220:
                if trading(area, end):
                    dates.append(end.isoformat())
                end -= dt.timedelta(days=1)
            dates.reverse()
            db.executemany("INSERT INTO sessions VALUES(?)", [(day,) for day in dates])
            for name, base in (
                [("US10Y.GBOND", 4.0), ("US3M.GBOND", 3.7)]
                if area == "us"
                else [("FR10Y.GBOND", 3.0)]
            ):
                db.executemany(
                    "INSERT INTO series VALUES(?,?,?)",
                    [
                        (name, day, base + 0.1 * math.sin(i))
                        for i, day in enumerate(dates)
                    ],
                )
            rng = random.Random(8225 if area == "fr" else 9274)
            for i, code in enumerate(
                [
                    "CAC" if area == "fr" else "SPY",
                    "LUMEN",
                    "ASTER",
                    "BRISA",
                    "POLAR",
                    "TERRA",
                    "MAREA",
                    "ALIZE",
                    "SYLVE",
                    "CIRRO",
                    "NIMBE",
                    "FLORA",
                    "VISTA",
                ]
            ):
                if i:
                    for m in {d[:7] for d in dates}:
                        db.execute("INSERT INTO universe VALUES(?,?,?)", (m, code, i))
                    db.execute(
                        "INSERT INTO sector VALUES(?,?)",
                        (
                            code,
                            [
                                "Industrials",
                                "Technology",
                                "Energy",
                                "Healthcare",
                                "Transport",
                                "Finance",
                            ][i % 6],
                        ),
                    )
                price = 75 + 5 * i
                for j, day in enumerate(dates):
                    start = price + rng.uniform(-0.45, 0.45)
                    drift = (0.16 if i < 7 else -0.16) if i else 0.1
                    if j >= 190:
                        drift = (0.75 - 0.067 * i) if i < 7 else -0.36 - 0.02 * (i - 7)
                    price = (
                        start
                        + drift
                        + rng.uniform(-1.25, 1.25)
                        + 0.27 * math.sin(j * 0.29)
                    )
                    h = max(price, start) + rng.uniform(0.28, 1.35)
                    l = min(price, start) - rng.uniform(0.23, 1.22)
                    db.execute(
                        "INSERT INTO bars VALUES(?,?,?,?,?,?,?,NULL)",
                        (
                            code,
                            day,
                            round(price, 2),
                            rng.randint(240000, 2100000),
                            round(start, 2),
                            round(h, 2),
                            round(l, 2),
                        ),
                    )
                suffix = "PA" if area == "fr" else "US"
                with sqlite3.connect(folder / "views.sqlite") as other:
                    (folder / "views.sqlite").chmod(0o600)
                    other.execute(
                        "CREATE TABLE IF NOT EXISTS cache(source TEXT, symbol TEXT, asof TEXT, body TEXT, PRIMARY KEY(source,symbol))"
                    )
                    stats = dict(
                        name=code + " Group",
                        updated=dates[-1],
                        symbol=code + "." + suffix,
                        sector="Technology",
                        country="",
                        currency="USD",
                        quote="USD",
                        yearly=[],
                        quarterly=[],
                        snapshot=dict(
                            PERatio=10.4 + 1.6 * i,
                            ProfitMargin=(9 + i * 2) / 100,
                            ReturnOnEquityTTM=0.11 + i / 120,
                        ),
                    )
                    other.execute(
                        "INSERT OR REPLACE INTO cache VALUES(?,?,?,?)",
                        ("accounts", code + "." + suffix, dates[-1], json.dumps(stats)),
                    )
                path = folder / "raw" / dt.date.today().isoformat()
                path.mkdir(exist_ok=True, parents=True)
                lines = [
                    "Market breadth improves as cyclical sectors lead",
                    "New facilities open ahead of schedule",
                    "Operating margins rise in latest results",
                    "Board outlines capital spending plans",
                    "Orders increase for a second quarter",
                    "Annual outlook holds as input costs rise",
                ]
                with gzip.open(
                    path / ("news-" + code.lower() + ".json.gz"), "wt"
                ) as dest:
                    json.dump(
                        [
                            dict(
                                title=lines[i % len(lines)],
                                link="https://example.com/company",
                                date=dates[-1],
                            )
                        ],
                        dest,
                    )
            slot = "0930" if area == "fr" else "1530"
            suffix = "PA" if area == "fr" else "US"
            stamp = dates[-10] + "-" + slot
            prior = dates[-11]
            baskets = []
            for side, codes in [
                ("long", ["LUMEN", "ASTER", "BRISA", "POLAR", "TERRA"]),
                ("short", ["ALIZE", "SYLVE", "CIRRO", "NIMBE", "FLORA"]),
            ]:
                picks = [
                    {
                        "symbol": code + "." + suffix,
                        "price": db.execute(
                            "SELECT close FROM bars WHERE code=? AND date=?",
                            (code, prior),
                        ).fetchone()[0],
                    }
                    for code in codes
                ]
                baskets.append(dict(side=side, picks=picks))
            (folder / "briefs").mkdir(exist_ok=True)
            data = {
                "slot": stamp,
                area: dict(
                    date=prior,
                    expected=prior,
                    area=area,
                    original=False,
                    open=True,
                    baskets=baskets,
                ),
            }
            (folder / "briefs" / (stamp + ".json")).write_text(json.dumps(data))
    (folder / "markets.json").write_text(json.dumps(config))
    (private / "desks.json").write_text(json.dumps(config))
    (folder / "research.json").write_text(json.dumps(dict(home=str(folder))))


if __name__ == "__main__":
    exe = root / "target/release/chat-with-fundamentals"
    if not exe.exists():
        raise SystemExit("Build CWF first with cargo build --release --locked")
    with tempfile.TemporaryDirectory(prefix="cwf-sample-") as temp:
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("SLMAR_QUANT_", "EODHD_", "CWF_", "OPENROUTER_"))
        }
        fixture(Path(temp), exe, env)
        env["CWF_EXAMPLE"] = "1"
        print(
            "Fictional practice session. Its Views and notes disappear on exit.",
            flush=True,
        )
        args = ["--no-browser"] if "--no-browser" in sys.argv else []
        with subprocess.Popen([exe, "--port", "0", *args], env=env) as process:
            try:
                process.wait()
            except KeyboardInterrupt:
                if process.poll() is None:
                    process.terminate()
                process.wait()
