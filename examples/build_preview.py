"""Rebuild the offline preview from a *temporary fictional* CWF workspace.

There is deliberately no option to export a configured workspace, private
symbol list, database, model, credentials or market feed.
"""

import argparse
import datetime as dt
import http.client
import json
import math
import os
from pathlib import Path
import random
import sqlite3
import subprocess
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SESSION = "2026-06-16"
NAMES = [
    ("LUMEN", "Technology"),
    ("BRISA", "Health care"),
    ("POLAR", "Industrials"),
    ("TERRA", "Materials"),
    ("ASTRA", "Energy"),
    ("CIRRO", "Technology"),
    ("VERDE", "Utilities"),
    ("RIVAS", "Industrials"),
    ("MAREA", "Technology"),
    ("SYLVE", "Health care"),
    ("CANTO", "Utilities"),
    ("NIMBE", "Retail"),
    ("ALIZE", "Materials"),
    ("VELA", "Energy"),
    ("ARTO", "Technology"),
    ("LIRIO", "Retail"),
]


def price_samples():
    end = dt.date.fromisoformat(SESSION)
    days = []
    while len(days) < 84:
        if end.weekday() < 5 and end.isoformat() not in (
            "2026-02-16",
            "2026-04-03",
            "2026-05-25",
        ):
            days.append(end.isoformat())
        end -= dt.timedelta(days=1)
    days.reverse()
    for i, (name, sector) in enumerate(NAMES):
        rand = random.Random(7410 + i)
        p = 63 + i * 4.2
        bars = []
        direction = 1 if i < 7 or i == 14 else -1
        for j, d in enumerate(days):
            opening = p * (1 + rand.uniform(-0.005, 0.005))
            step = direction * (0.0012 if j < 62 else (0.0075 - 0.00077 * (i % 7)))
            move = step + rand.uniform(-0.015, 0.015) + 0.002 * math.cos(j * 0.46 + i)
            if j == 83 and i in (5, 12):
                move = direction * 0.041
            if j == 83 and i in (3, 10):
                move = -direction * 0.027
            p = opening * (1 + move)
            high = max(opening, p) * (1 + rand.uniform(0.001, 0.012))
            low = min(opening, p) * (1 - rand.uniform(0.001, 0.012))
            volume = (
                rand.randint(160_000, 1_380_000)
                if i < 14
                else rand.randint(11_000, 33_000)
            )
            bars.append(
                [
                    d,
                    round(p, 2),
                    volume,
                    round(p, 2),
                    round(opening, 2),
                    round(high, 2),
                    round(low, 2),
                ]
            )
        yield name, sector, bars


def seed(folder, archive=True):
    path = folder / "views.sqlite"
    path.touch(mode=0o600)
    with sqlite3.connect(path) as cache, sqlite3.connect(
        folder / "synthetic.sqlite"
    ) as db:
        cache.execute(
            "CREATE TABLE cache(source TEXT,symbol TEXT,asof TEXT,body TEXT,PRIMARY KEY(source,symbol))"
        )
        db.execute(
            "CREATE TABLE bars(code TEXT,date TEXT,close REAL,volume INTEGER,open REAL,high REAL,low REAL,flag TEXT,PRIMARY KEY(code,date))"
        )
        for code, sector, bars in price_samples():
            ticker = code + ".US"
            db.executemany(
                "INSERT INTO bars VALUES(?,?,?,?,?,?,?,NULL)",
                [(code, d, c, v, o, h, low) for d, c, v, _, o, h, low in bars],
            )
            cache.execute(
                "INSERT INTO cache VALUES(?,?,?,?)",
                (
                    "accounts",
                    ticker,
                    SESSION,
                    json.dumps(
                        dict(symbol=ticker, sector=sector, updated=SESSION, snapshot={})
                    ),
                ),
            )
            cache.execute(
                "INSERT INTO cache VALUES(?,?,?,?)",
                ("prices", ticker, SESSION, json.dumps(dict(bars=bars))),
            )
    if archive:
        (folder / "markets.json").write_text(
            json.dumps({"us": str(folder / "synthetic.sqlite")})
        )


def sample_env(folder):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("EODHD_", "CWF_", "SLMAR_QUANT_", "OPENROUTER_"))
    }
    return dict(
        env,
        CWF_NO_MODEL="1",
        CWF_HOME=str(folder),
        SLMAR_QUANT_HOME=str(folder),
        CWF_EXAMPLE="1",
    )


def snapshot(exe):
    with tempfile.TemporaryDirectory(prefix="cwf-preview-") as directory:
        folder = Path(directory)
        seed(folder)
        p = subprocess.Popen(
            [exe, "--port", "0", "--no-browser"],
            env=sample_env(folder),
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            p.stdout.readline()
            url = urlsplit(p.stdout.readline().strip())
            assert url.hostname == "127.0.0.1" and url.fragment
            http_client = http.client.HTTPConnection("127.0.0.1", url.port, timeout=10)

            def call(name, body):
                http_client.request(
                    "POST",
                    "/api/" + name,
                    json.dumps(body),
                    {
                        "Origin": "http://" + url.netloc,
                        "X-CWF-Session": url.fragment,
                        "Content-Type": "application/json",
                    },
                )
                r = http_client.getresponse()
                assert r.status == 200, "The synthetic workspace could not be read"
                return json.loads(r.read())

            data = {"date": SESSION, "companies": {}, "screens": {}}
            for code, sector, bars in price_samples():
                sym = code + ".US"
                series = call("chart", {"symbol": sym})
                assert series["tape"]["date"] == SESSION and series["review"]["levels"]
                data["companies"][sym] = dict(
                    bars=[[d, c, v, o, h, low] for d, c, v, _, o, h, low in bars[-40:]],
                    levels=series["review"]["levels"],
                    setup=series["review"]["facts"]["setup"],
                    side=series["review"]["facts"]["side"],
                    sector=sector,
                )
            for days in (5, 21):
                report = call(
                    "rank",
                    dict(
                        kind="longs",
                        area="us",
                        count=5,
                        days=days,
                        symbols=list(data["companies"]),
                        interval="1D",
                        width="full",
                    ),
                )
                assert (
                    report["date"] == SESSION
                    and report["previous"]
                    and report["coverage"] == len(NAMES)
                )
                selected = {
                    g["side"] + "s": [x["symbol"] for x in g["picks"]]
                    for g in report["baskets"]
                }
                assert len(selected["longs"]) == len(selected["shorts"]) == 5
                data["screens"][str(days)] = {
                    "picks": selected,
                    "prior": report["previous"],
                    "audit": report["audit"],
                }
                print(
                    days,
                    "sessions",
                    selected,
                    "previous",
                    report["previous"]["longs"],
                    report["previous"]["shorts"],
                )
            http_client.close()
            return data
        finally:
            p.terminate()
            p.wait(timeout=10)


def html(data):
    css = (ROOT / "ui/preview.css").read_text()
    js = (ROOT / "ui/preview.js").read_text()
    assert "</script" not in js.lower() and "</style" not in css.lower()
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Swing Hunter · Chat with Fundamentals</title>
<style>body{{margin:0;background:#101010;color:#eee}}main{{max-width:1260px;margin:auto;padding:clamp(12px,3vw,42px)}}{css}</style>
</head>
<body><main id="preview"></main><noscript>Enable JavaScript to explore this offline sample.</noscript>
<script>
(()=>{{
const snapshot={data.strip()}
{js}
window.cwfPreview(document.getElementById("preview"));
}})();
</script></body></html>
"""


def generate(path, text, check):
    if check:
        if path.read_text() != text:
            raise SystemExit(f"Regenerate {path.name} with examples/build_preview.py")
    else:
        path.write_text(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--binary", type=Path, default=ROOT / "target/release/chat-with-fundamentals"
    )
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--data-only", action="store_true")
    args = parser.parse_args()
    stock_data = (
        json.dumps(
            snapshot(args.binary),
            ensure_ascii=True,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).replace("<", "\\u003c")
        + ";\n"
    )
    generate(ROOT / "ui/preview-data.js", "const snapshot=" + stock_data, args.check)
    if not args.data_only:
        generate(ROOT / "docs/try-cwf.html", html(stock_data), args.check)
