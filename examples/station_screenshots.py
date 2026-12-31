"""Generate the v3.1 manual screenshots with fictional fixtures and the real Rust desktop.

Usage: python3 -B examples/station_screenshots.py PATH_TO_BINARY OUTPUT_DIRECTORY
The directory must be new. No account, external requests or model are needed.
"""

import datetime as dt
import gzip
import json
import math
import os
from pathlib import Path
import random
import runpy
import sqlite3
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CREATE = runpy.run_path(str(ROOT / "desk/tests/price_archive.py"))["create_store"]
NAMES = (
    "LUMEN.US",
    "POLAR.US",
    "ATLAS.PA",
    "CIRRO.US",
    "MAREA.US",
    "ALIZE.PA",
    "BRISA.US",
    "NIMBE.PA",
    "HAVRE.PA",
    "RIVAS.US",
    "LIRIO.PA",
    "VELA.US",
    "CANTO.PA",
    "SIRO.US",
    "VERDE.PA",
    "TERRA.PA",
)
STORIES = [
    "Lumen opens a second assembly line",
    "Lumen reports higher margins on factory systems",
    "New product launch moves to the next quarter",
    "Lumen signs a five-year service agreement",
]
WIRE = [
    "Chip equipment orders rise for a second month",
    "Energy shares fall as crude inventories rise",
    "Exporters gain ground as the euro eases",
    "Treasury yields edge up at the long end",
    "Freight volumes hold steady ahead of the holidays",
]
TIME = dt.datetime(2026, 12, 31, 16, 42, 30, tzinfo=dt.timezone.utc)
NOW = int(TIME.timestamp())


def weekdays(day, n):
    days = []
    while len(days) < n:
        if day.weekday() < 5 and (day.month, day.day) not in ((12, 25), (1, 1)):
            days.append(day)
        day -= dt.timedelta(days=1)
    return days[::-1]


def series(idx, days, fr):
    rng = random.Random(920 + idx)
    zone = ZoneInfo("Europe/Paris" if fr else "America/New_York")
    change = 84 if idx == 0 else rng.uniform(27, 155)
    rows = []
    hours = []
    for j, d in enumerate(days):
        op = change * (1 + rng.gauss(0, 0.004))
        change = op * (1 + rng.gauss(0.0008 + 0.004 * math.sin(j / 9 + idx), 0.013))
        hi = max(op, change) * (1 + rng.uniform(0.001, 0.012))
        lo = min(op, change) * (1 - rng.uniform(0.001, 0.012))
        volume = rng.randint(840000, 2950000)
        rows.append([d.isoformat(), change, volume, change, op, hi, lo])
    # Some controlled endings exercise each detector. Keep other symbols unmodified.
    if idx in (2, 4, 6, 9, 10, 12, 13, 15):
        scale = rows[-81][1]
        for j in range(-80, 0):
            p = scale * (1 + 0.038 * math.sin(j * 0.52) + j * 0.00012)
            if j >= -23 and idx in (2, 6, 9, 13):
                p = scale * (1 + 0.003 * math.sin(j))
            if j == -3:
                p = scale * 1.003
            if j == -2:
                p = scale
            width = 0.004 if j == -2 else 0.010
            rows[j][1:] = [p, 1100000, p, p * 0.998, p * (1 + width), p * (1 - width)]
        c = scale * (1.065 + idx * 0.0012)
        op = scale * (1.032 if idx % 2 == 0 else 1.001)
        rows[-1][1:] = [c, 3100000, c, op, c * 1.002, op * 0.995]
    if idx == 0:
        # A visible unfilled gap links the scanner, chart and next-open paper example.
        rows[-1][1:] = [105.40, 4896500, 105.40, 99.32, 105.86, 98.71]
    for row in rows:
        day = dt.date.fromisoformat(row[0])
        c, v, op = row[1], row[2], row[4]
        n = 8 if fr else 7
        last = op
        for k in range(n):
            start = dt.datetime.combine(
                day, dt.time(10 + k if fr else 9 + k, 0 if fr else 30), zone
            )
            close = (
                c
                if k == n - 1
                else op + (c - op) * (k + 1) / n + c * rng.uniform(-0.002, 0.002)
            )
            hours.append(
                [
                    int(start.timestamp()),
                    close,
                    v // n,
                    close,
                    last,
                    max(last, close) * 1.002,
                    min(last, close) * 0.998,
                ]
            )
            last = close
    return rows, hours


def populate(exe, home, env):
    store = CREATE(home)
    preview = subprocess.run(
        [exe, "--price-archive", "preview", "both"],
        cwd=home,
        env=env,
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    )
    dates = {
        m["market"]: dt.date.fromisoformat(m["target"])
        for m in json.loads(preview.stdout)["markets"]
    }
    stamp = dates["us"].isoformat()

    def cache(source, symbol, body):
        db.execute(
            "INSERT INTO cache VALUES(?,?,?,?)",
            (source, symbol, stamp, json.dumps(body)),
        )

    with sqlite3.connect(store) as db:
        db.execute("DELETE FROM members")
        prefs = dict(
            watch=NAMES[:8],
            selected=NAMES[0],
            feed="archive",
            frame="1D",
            labels=True,
            events=True,
            port=7497,
        )
        cache("settings", "station", prefs)
        for i, sym in enumerate(NAMES):
            fr = sym.endswith(".PA")
            area = "fr" if fr else "us"
            days = weekdays(dates[area], 320)
            db.execute(
                "INSERT INTO members VALUES(?,?,?,?)", (area, sym, i, "Industrials")
            )
            daily, hourly = series(i, days, fr)
            for kind, values in (("D", daily), ("H", hourly)):
                arr = json.dumps(values, separators=(",", ":"))
                db.execute(
                    "INSERT INTO series_data VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        sym,
                        kind,
                        str(days[0]),
                        str(days[-1]),
                        str(days[0]),
                        str(days[-1]) + "-22",
                        len(values),
                        json.dumps(values[-48:]),
                        gzip.compress(arr.encode()),
                    ),
                )
        days = weekdays(dates["us"], 320)
        quarters = []
        for i, v in enumerate([2.84, 2.52, 2.62, 2.24, 2.16, 1.98, 2.05, 1.84]):
            margin = [0.167, 0.151, 0.149, 0.158, 0.138, 0.119, 0.130, 0.115][i]
            end = dt.date(2026 - i // 4, 9, 30) - dt.timedelta(days=91 * (i % 4))
            quarters.append(
                dict(
                    date=str(end),
                    filed=str(end + dt.timedelta(days=28)),
                    fields=dict(
                        totalRevenue=v * 1e9,
                        netIncome=v * 1e9 * margin,
                        netMargin=margin,
                        operatingMargin=margin + 0.047,
                    ),
                )
            )
        cache(
            "accounts",
            NAMES[0],
            dict(
                name="Lumen Robotics · Demo",
                currency="USD",
                sector="Industrials",
                updated=stamp,
                quarterly=quarters,
                yearly=[],
                snapshot=dict(
                    TrailingPE=23.18,
                    ForwardPE=20.09,
                    PriceBookMRQ=4.31,
                    DividendYield=0.0137,
                    MarketCapitalization=38.45e9,
                    ReturnOnEquityTTM=0.192,
                ),
            ),
        )
        recent = [
            dict(
                date=str(days[-1] - dt.timedelta(days=i)),
                title=title,
                link=f"https://example.org/demo/{i}",
            )
            for i, title in enumerate(STORIES)
        ]
        cache("news", NAMES[0], recent)
        cache(
            "news-history",
            NAMES[0],
            [
                dict(date=str(days[-k]), title=title)
                for k, title in zip((14, 32, 64, 80), WIRE)
            ],
        )
    rates = home / "rates.sqlite"
    with sqlite3.connect(rates) as db:
        db.execute("CREATE TABLE series(name TEXT,date TEXT,value REAL)")
        for i, (term, v) in enumerate(
            zip(("3M", "2Y", "5Y", "10Y", "30Y"), (3.83, 3.72, 3.93, 4.14, 4.42))
        ):
            for j, d in enumerate(days[-22:]):
                db.execute(
                    "INSERT INTO series VALUES(?,?,?)",
                    (
                        "US" + term + ".GBOND",
                        str(d),
                        v + (i - 1) * 0.004 * (j - 21) + 0.018 * math.sin(j - 21),
                    ),
                )
    (home / "markets.json").write_text(json.dumps({"us": str(rates)}))


def market():
    keys = "SP ^NDX FCE ^VIX BZ=F GC=F HG=F EURUSD=X GBPUSD=X JPY=X EURCHF=X XLK XLV XLY XLC XLP XLF XLE XLI XLU XLRE XLB".split()
    prices = [
        6237,
        21470,
        7850,
        16.7,
        72.55,
        3152.1,
        4.58,
        1.0842,
        1.2721,
        149.02,
        0.9421,
    ]
    changes = [
        0.73,
        1.05,
        -0.28,
        -2.36,
        -1.34,
        0.65,
        0.92,
        -0.34,
        0.28,
        0.46,
        -0.18,
        1.48,
        -0.48,
        0.93,
        1.24,
        -0.24,
        0.47,
        -1.2,
        0.53,
        -0.72,
        0.24,
        0.17,
    ]
    quotes = {}
    for i, (key, pct) in enumerate(zip(keys, changes)):
        rng = random.Random(i + 501)
        price = prices[i] if i < len(prices) else 100 + i
        values = [100]
        for _ in range(35):
            values.append(values[-1] + pct / 36 + rng.gauss(0, 0.12))
        quotes[key] = dict(
            price=price,
            pct=pct,
            at=NOW - 900,
            lag="Delayed",
            source="Demo",
            series=values,
        )
    news = [
        dict(at=NOW - 1800 * k, title=t, source="Demo wire") for k, t in enumerate(WIRE)
    ]
    return dict(
        now=NOW,
        us=dict(symbol="SP", open=True, close=NOW + 15450, next=NOW + 337650),
        fr=dict(symbol="FCE", open=False, next=NOW + 314250),
        quotes=quotes,
        news=news,
        offline=False,
        full=True,
    )


def broker():
    rng = random.Random(44)
    bars = []
    price = 102.74
    for i in range(130):
        op = price
        price += rng.gauss(0.017 + 0.04 * math.sin(i / 8), 0.11)
        bars.append(
            dict(
                time=NOW - 30 - 60 * (129 - i),
                open=op,
                close=price,
                low=min(op, price) - 0.04,
                high=max(op, price) + 0.04,
                volume=rng.randrange(1000, 12000),
            )
        )
    price = round(price, 2)
    quotes = {
        name: dict(
            mode="Live",
            last=price + 2 * i,
            close=price + 2 * i - 0.92 * math.cos(i),
            updated=NOW * 1000,
            bid=price - 0.01,
            ask=price + 0.01,
            bid_size=340,
            ask_size=610,
        )
        for i, name in enumerate(NAMES[:8])
    }
    quotes[NAMES[0]]["close"] = 105.40
    quotes[NAMES[2]] = dict(mode="Delayed")
    book = {
        side: [
            dict(price=price + k * mult / 100, size=rng.randrange(10, 95) * 10)
            for k in range(1, 6)
        ]
        for side, mult in [("bids", -1), ("asks", 1)]
    }
    for side, field in [("bids", "bid_size"), ("asks", "ask_size")]:
        quotes[NAMES[0]][field] = book[side][0]["size"]
    prints = [
        dict(
            time=NOW - j * 3,
            price=price if j == 0 else price - rng.randrange(0, 5) / 100,
            size=rng.randrange(1, 9) * 50,
            venue="DEMO",
        )
        for j in range(12)
    ]
    return dict(
        phase="connected",
        port=7497,
        quotes=quotes,
        book=book,
        tape=dict(bars=bars, trades=prints),
        watch=dict(symbols=NAMES[:8], selected=NAMES[0], trades=True, depth=True),
    )


def capture(browser, url, out):
    page = browser.new_page(
        viewport={"width": 1480, "height": 960}, locale="en-US", timezone_id="UTC"
    )
    page.set_default_timeout(15000)
    page.clock.set_fixed_time(TIME)
    errors = []
    page.on("pageerror", lambda e: errors.append(type(e).__name__))
    page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)

    def route(r):
        req = r.request
        u = urlsplit(req.url)
        if u.netloc != url.netloc:
            errors.append("Unexpected non-local request")
            return r.abort()
        if u.path == "/api/pulse":
            return r.fulfill(json=market())
        if u.path == "/api/init":
            response = r.fetch()
            return r.fulfill(
                response=response, json={**response.json(), "terminal": True}
            )
        if u.path == "/api/terminal":
            return r.fulfill(json=broker())
        if u.path.startswith("/api/"):
            ok = u.path[5:] in (
                "preferences",
                "station_settings",
                "models",
                "records",
                "station_rates",
                "llm_status",
            )
            if u.path == "/api/universes":
                ok = req.post_data_json.get("action") in (
                    "list",
                    "stationBars",
                    "pricePreview",
                    "researchScenarios",
                    "progress",
                )
            if not ok:
                errors.append("Unexpected API call " + u.path)
                return r.abort()
        r.continue_()

    page.route("**/*", route)
    page.goto(url.geturl())

    def click(name):
        page.locator(f'[data-go="{name}"]:visible').first.click()

    def snap(name):
        page.mouse.move(1, 1)
        page.evaluate("document.fonts.ready")
        assert not urlsplit(page.url).fragment
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors, errors
        print("Capturing", name, flush=True)
        page.screenshot(
            path=str(out / (name + ".png")), animations="disabled", full_page=True
        )

    expect(page.locator("#chartArea canvas")).to_be_visible()
    expect(page.locator("#watches")).not_to_contain_text("N/A")
    expect(page.locator("#archiveStatus")).to_contain_text("US")
    expect(page.locator("#sideMarkets")).to_contain_text("sector")
    expect(page.locator("#instrument")).to_contain_text("Lumen Robotics")
    click("askPe")
    snap("station")
    click("Dashboard")
    snap("dashboard")
    click("Station")
    click("Scanner")
    expect(page.locator("dialog .paperintro")).to_contain_text("Top five in each group")
    expect(page.locator("dialog .papergrid article")).to_have_count(6)
    expect(
        page.locator(".papergrid article").filter(has_text="Gap and hold")
    ).to_contain_text("LUMEN.US")
    snap("scanner")
    click("close")
    click("Paper lab")
    expect(page.locator("dialog .papergrid article")).to_have_count(6)
    snap("paper-lab")
    click("close")
    click("Research")
    expect(page.locator("#monte .mcPlot svg")).to_be_visible()
    click("mctime:63")
    snap("research")
    click("close")
    click("feed:ib")
    click("askSpread")
    expect(page.locator("#sales")).to_contain_text("DEMO")
    snap("ibkr")
    page.close()


def main():
    exe = Path(sys.argv[1]).resolve(strict=True)
    out = Path(sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        env = dict(
            PATH=os.defpath,
            HOME=folder,
            CWF_HOME=folder,
            SLMAR_QUANT_HOME=folder,
            CWF_NO_PUBLIC_QUOTES="1",
            CWF_NO_QUOTES="1",
            CWF_NO_MODEL="1",
        )
        populate(exe, home, env)
        app = subprocess.Popen(
            [exe, "--station", "--port", "0", "--no-browser"],
            env=env,
            cwd=home,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            app.stdout.readline()
            url = urlsplit(app.stdout.readline().strip())
            assert (
                url.hostname == "127.0.0.1" and url.path == "/station" and url.fragment
            )
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                capture(browser, url, out)
                browser.close()
        finally:
            app.terminate()
            app.wait(timeout=10)


if __name__ == "__main__":
    os.umask(0o077)
    main()
