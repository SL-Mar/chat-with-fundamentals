"""Exercise the desktop station without a provider, model or broker connection."""

import datetime as dt
import gzip
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright
from price_archive import create_store
from ibkr_feed import fields, frame as read_frame, message, receive, request, send

END = dt.date(2026, 3, 16)


def fixture(home):
    store = create_store(home)
    settings = dict(
        watch=["TEST.US", "DEMO.PA"],
        selected="TEST.US",
        frame="1D",
        feed="archive",
        port=7497,
        labels=True,
        events=True,
    )
    with sqlite3.connect(store) as db:
        db.execute(
            "INSERT INTO cache VALUES('settings','station',?,?)",
            (END.isoformat(), json.dumps(settings)),
        )
        for symbol in settings["watch"]:
            paris = symbol.endswith(".PA")
            tz = ZoneInfo("Europe/Paris" if paris else "America/New_York")
            daily, hourly = [], []
            for n in range(384, -1, -1):
                day = END - dt.timedelta(days=n)
                if day.weekday() > 4:
                    continue
                close = 80 + (384 - n) / 30 + (n % 7) * 0.1
                if day == END:
                    close = 100
                daily.append(
                    [
                        day.isoformat(),
                        close,
                        700,
                        close,
                        close - 0.2,
                        close + 0.3,
                        close - 0.4,
                    ]
                )
                if n < 60:
                    for hour in range(10, 18) if paris else range(9, 16):
                        local = dt.datetime.combine(
                            day, dt.time(hour, 0 if paris else 30), tz
                        )
                        hourly.append(
                            [
                                int(local.timestamp()),
                                close,
                                100,
                                close,
                                close - 0.2,
                                close + 0.3,
                                close - 0.4,
                            ]
                        )
            for kind, rows in (("D", daily), ("H", hourly)):
                db.execute(
                    "INSERT INTO series_data VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        symbol,
                        kind,
                        daily[0][0],
                        END.isoformat(),
                        daily[0][0],
                        END.isoformat() + "-22",
                        len(rows),
                        # Older hourly archives have no coverage tail.
                        "" if kind == "H" else json.dumps(rows[-24:]),
                        gzip.compress(json.dumps(rows).encode()),
                    ),
                )


def visit(browser, url):
    page = browser.new_page(viewport=dict(width=1440, height=900))
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda e: errors.append(e.message))

    def check_response(response):
        if response.status >= 400:
            errors.append((response.status, urlsplit(response.url).path))

    page.on("response", check_response)

    def intercept(route):
        req = route.request
        target = urlsplit(req.url)
        blocked = target.netloc != url.netloc or target.path in (
            "/api/data",
            "/api/terminal",
            "/api/station_digest",
            "/api/market_read",
            "/api/view_coder",
        )
        if target.path == "/api/universes" and req.method == "POST":
            blocked |= req.post_data_json["action"] in ("priceStart", "start")
        if blocked:
            errors.append(("unexpected request", target.path))
            return route.abort()
        route.continue_()

    page.route("**/*", intercept)
    page.goto(url.geturl())

    def click(key):
        page.locator(f'[data-go="{key}"]:visible').first.click()

    chart = page.locator("#chartArea canvas")
    expect(chart).to_be_visible()
    assert not urlsplit(page.url).fragment
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    expect(page.locator("#instrument")).to_contain_text("TEST")
    for frame in ("1H", "1W", "1D"):
        click("time:" + frame)
        expect(chart).to_be_visible()
    click("preferences")
    expect(page.locator("#defaultSaved")).to_be_visible()
    click("close")
    click("feed:ib")
    expect(page.locator("#port")).to_be_visible()
    expect(page.locator("dialog")).to_contain_text("Market data disabled")
    expect(chart).to_have_count(0)
    click("close")
    click("Research")
    expect(page.locator("#monte .mcPlot svg")).to_be_visible()
    click("mctime:63")
    expect(page.locator("#monte")).to_contain_text("63 sessions")
    click("close")
    click("feed:archive")
    click("Paper lab")
    cards = page.locator("dialog .papergrid article")
    expect(cards).to_have_count(6)
    click("lab:1H")
    expect(cards).to_have_count(6)
    click("close")
    click("Dashboard")
    expect(page.locator("#dashUpdate")).to_be_visible()
    click("Station")
    click("Scanner")
    for frame in ("1D", "1H"):
        if frame == "1H":
            click("scantime:1H")
        intro = page.locator("dialog .paperintro")
        expect(intro).to_contain_text("Top five in each group")
        expect(intro).to_contain_text("FR · " + END.isoformat())
        assert intro.inner_text().count("1/1 covered") == 2
        expect(cards).to_have_count(6)
        if frame == "1D":
            expect(cards.first).to_contain_text("DEMO.PA")
    click("close")
    click("pick:DEMO.PA")
    expect(page.locator("#instrument")).to_contain_text("DEMO")
    click("universe")
    expect(page.locator("#universeReview")).to_be_visible()
    expect(page.locator('[data-go="confirmReview"]')).to_have_count(0)
    click("close")
    click("item:DEMO.PA")
    click("remove:DEMO.PA")
    expect(page.locator('[data-key="DEMO.PA"]')).to_have_count(0)
    click("undo")
    click("Scanner")
    click("custom")
    expect(page.locator("#scan-area")).to_be_enabled()
    page.locator("#goStation").click()
    expect(chart).to_be_visible()
    expect(page.locator('[data-key="DEMO.PA"]')).to_have_count(1)
    assert not errors, errors
    page.close()


def broker_visit(browser, url, server):
    """Drive the station against a fictional local socket using the actual Rust bridge."""
    page = browser.new_page(viewport=dict(width=1440, height=900))
    errors = []
    page.on("pageerror", lambda e: errors.append(e.message))
    port = server.getsockname()[1]

    def restrict(route):
        req = route.request
        target = urlsplit(req.url)
        if target.netloc != url.netloc or (
            target.path == "/api/terminal"
            and req.post_data_json.get("port", port) != port
        ):
            errors.append("Unexpected destination")
            return route.abort()
        route.continue_()

    page.route("**/*", restrict)
    page.goto(url.geturl())

    def click(key):
        page.locator(f'[data-go="{key}"]:visible').first.click()

    expect(page.locator("#chartArea canvas")).to_be_visible()
    click("feed:ib")
    page.locator("#port").select_option(str(port))
    click("connect")
    with server.accept()[0] as s:
        s.settimeout(5)
        assert receive(s, 4) == b"API\0"
        assert read_frame(s).startswith(b"v")
        send(s, 0, b"223\x0020261230 09:00:00 UTC\0")
        request(s, 71)
        send(s, 9, message((1, 100)))
        send(s, 15, message((1, "PRIVATE_FIXTURE")))
        assert request(s, 59)[1][1] == 1
        for _ in range(3):
            code, req = request(s, 1, 97)
            ident = req[1]
            sym = fields(req[2])[2]
            if code == 1:
                send(s, 58, message((1, ident), (2, 1 if sym == b"TEST" else 3)))
                send(
                    s,
                    1,
                    message(
                        (1, ident),
                        (2, 4 if sym == b"TEST" else 68),
                        (3, 10.02),
                        (4, "100"),
                    ),
                )
            else:
                assert sym == b"TEST"
                trade = message(
                    (1, int(time.time())), (3, 10.02), (4, "60"), (5, "EXCH")
                )
                send(s, 99, message((1, ident), (2, 1), (3, trade)))
        expect(page.locator("#feedStatus")).to_contain_text("Live")
        expect(page.locator("#instrument .last")).to_have_text("10.02")
        expect(page.locator('[data-key="DEMO.PA"]')).to_contain_text("Delayed")
        expect(page.locator("#sales")).to_contain_text("EXCH")
        expect(page.locator("#chartArea canvas")).to_be_visible()
        click("depth")
        _, depth = request(s, 10)
        row = message(
            (1, 0), (2, 0), (3, 1), (4, 10.01), (5, "50"), (6, "EXCH"), (7, 1)
        )
        send(s, 13, message((1, depth[1]), (2, row)))
        expect(page.locator("#depth")).to_contain_text("10.01")
        click("feed:archive")
        expect(page.locator("#instrument .last")).to_have_text("100.00")
        click("feed:ib")
        expect(page.locator("#instrument .last")).to_have_text("10.02")
        page.locator("#conn").click()
        click("disconnect")
        expect(page.locator("#conn")).to_contain_text("Offline")
        expect(page.locator("#instrument .last")).to_have_text("100.00")
    assert not errors, errors
    page.close()


def run(binary, home, server=None):
    fixture(home)
    env = dict(
        PATH=os.defpath,
        HOME=str(home),
        CWF_HOME=str(home),
        SLMAR_QUANT_HOME=str(home),
        CWF_NO_PUBLIC_QUOTES="1",
        CWF_NO_MODEL="1",
        CWF_NO_QUOTES="1",
    )
    if server:
        del env["CWF_NO_QUOTES"]
        env["CWF_IBKR_PORT"] = str(server.getsockname()[1])
    app = subprocess.Popen(
        [binary, "--station", "--port", "0", "--no-browser"],
        env=env,
        cwd=home,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        app.stdout.readline()
        url = urlsplit(app.stdout.readline().strip())
        assert url.hostname == "127.0.0.1" and url.path == "/station" and url.fragment
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            if server:
                broker_visit(browser, url, server)
            else:
                visit(browser, url)
            browser.close()
    finally:
        if app.poll() is None:
            app.terminate()
            app.wait(timeout=10)


if __name__ == "__main__":
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as home:
        run(Path(sys.argv[1]).resolve(strict=True), Path(home))
    with tempfile.TemporaryDirectory() as home, socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(5)
        run(Path(sys.argv[1]).resolve(strict=True), Path(home), server)
    print(
        "PASS station with simulated TWS, quote modes, trades, depth, archive isolation and disconnect"
    )
    print(
        "PASS offline station, charts, six setups, cross-market scans, research, update guards, watchlist and workspace"
    )
