"""Named local universes, typed financial rankings, persistence and hourly data.
Uses isolated synthetic SQLite records. Never starts a provider download.
"""

from pathlib import Path
import gzip
import json
import math
import os
import runpy
import sqlite3
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright, expect

demo = runpy.run_path(str(Path(__file__).resolve().parents[2] / "examples/try_cwf.py"))


def seed(path):
    with sqlite3.connect(path / "fr.sqlite") as db:
        dates = [r[0] for r in db.execute("SELECT date FROM sessions ORDER BY date")]
    with sqlite3.connect(path / "views.sqlite") as db:
        for country, tag, suffix in [
            ("it", "ITA", "MI"),
            ("nl", "NLD", "AS"),
            ("be", "BEL", "BR"),
        ]:
            key = country + "-5-10"
            db.execute(
                "INSERT INTO sets VALUES(?,?,?,?,?,?,?)",
                (key, tag + " 5", country, 5, 10, "capitalization", dates[-1]),
            )
            sessions = [
                d for d in dates if country != "it" or d[5:] not in ("12-24", "12-31")
            ]
            for index, code in enumerate(["LUMEN", "ASTER", "BRISA", "NIMBE", "VISTA"]):
                symbol = code + "." + suffix
                db.execute(
                    "INSERT INTO members VALUES(?,?,?,?)",
                    (key, symbol, index, "Group " + str(index)),
                )
                bars = []
                for i, d in enumerate(sessions):
                    p = (
                        62
                        + index * 2
                        + i * (0.1 if index <= 2 else -0.07)
                        + math.sin(i / 17)
                        + i * index * 0.001
                    )
                    bars.append([d, p, 800000, p, p - 0.1, p + 0.15, p - 0.25])
                if index == 4:
                    bars.pop()
                db.execute(
                    "INSERT INTO series_data VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        symbol,
                        "D",
                        bars[0][0],
                        bars[-1][0],
                        bars[0][0],
                        "",
                        len(bars),
                        json.dumps(bars[-23:]),
                        gzip.compress(json.dumps(bars).encode()),
                    ),
                )
                latest = bars[-1]
                stock = dict(
                    bars=bars,
                    tape=dict(
                        date=latest[0],
                        close=latest[1],
                        day=0.01,
                        volume_ratio20=1.2,
                        sma20=latest[1] - 1,
                        sma50=latest[1] - 2,
                    ),
                )
                db.execute(
                    "INSERT INTO cache VALUES(?,?,?,?)",
                    ("prices", symbol, dates[-1], json.dumps(stock)),
                )
                years = []
                for y in range(3):
                    fields = dict(
                        totalAssets=160 - y * 5,
                        netIncome=11 - y * 2,
                        totalCashFromOperatingActivities=13 - y,
                        longTermDebt=25 + y,
                        currentRatio=2 - y / 10,
                        commonStockSharesOutstanding=100 + y,
                        grossMargin=0.5 - y / 100,
                        totalRevenue=200 - y * 12,
                    )
                    if index == 1:
                        fields["commonStockSharesOutstanding"] = 100 - y
                    if index == 2:
                        fields.pop("longTermDebt")
                    years.append(
                        dict(
                            date=str(2025 - y) + "-12-31",
                            filed=str(2026 - y) + "-03-05",
                            fields=fields,
                        )
                    )
                profile = dict(
                    symbol=symbol,
                    quote="EUR",
                    currency="EUR",
                    name=code.capitalize() + " Research",
                    yearly=years,
                    quarterly=[],
                    snapshot=dict(
                        MarketCapitalization=(9 - index) * 1e9,
                        PERatio=10 + index,
                        DividendYield=1000 if index == 0 else 0.03 + index / 100,
                        ReturnOnEquityTTM=0.2 + index / 100,
                    ),
                )
                db.execute(
                    "INSERT INTO cache VALUES(?,?,?,?)",
                    ("accounts", symbol, dates[-1], json.dumps(profile)),
                )


def exercise(page, url, path, proof):
    page.set_default_timeout(10000)
    problems = []
    page.on("pageerror", lambda e: problems.append(str(e)))

    def guard(route):
        req = route.request
        endpoint = req.url.rsplit("/", 1)[1]
        if (
            not req.url.startswith(url.split("#")[0])
            or endpoint
            in [
                "data",
                "market_read",
                "view_coder",
                "market_plan",
                "design",
                "scan",
                "factor_plan",
            ]
            or (endpoint == "universes" and req.post_data_json["action"] == "start")
        ):
            problems.append(endpoint)
            return route.abort()
        return route.continue_()

    page.route("**/*", guard)
    loc = page.locator

    def nav(name):
        if page.viewport_size["width"] < 951:
            loc("#railShow").click()
        loc("[data-nav=" + name + "]").click()

    def ask(q):
        nav("home")
        box = loc("#compose textarea")
        box.fill(q)
        box.press("Enter")

    def shot(name):
        if proof:
            page.mouse.move(2, 2)
            page.wait_for_timeout(300)
            page.screenshot(
                path=str(proof / (name + ".png")), animations="disabled", caret="hide"
            )

    page.goto(url)
    nav("universes")
    expect(loc(".u-item")).to_have_count(2)
    seed(path)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(loc(".u-item")).to_have_count(5)
    italy = loc(".u-item[data-id=it-5-10]")
    expect(italy).to_contain_text("1 close missing")
    italy.locator("[data-universe=coverage]").click()
    expect(loc(".u-gaps").first).to_contain_text("VISTA.MI")
    loc("#u-gaps-only").click()
    expect(loc(".u-quote")).to_contain_text("Daily gaps only · 1 listing")
    expect(loc(".u-quote")).to_contain_text("Up to 1 estimated API credit")
    page.keyboard.press("Escape")
    shot("test-coverage")
    ask("Research: cointegration tests")
    expect(loc(".paper-list article").first).to_contain_text("MacKinnon")
    shot("test-papers")
    loc("#paper-add summary").click()
    loc("#paper-add input").fill("Personal research note")
    loc("#paper-add textarea").fill("A cointegration test on this synthetic test fixture. <b>Plain text</b>")
    loc("#paper-add button").click()
    expect(loc(".paper-list")).to_contain_text("<b>Plain text</b>")
    loc("[data-remove]").click()
    expect(loc(".paper-list")).not_to_contain_text("Personal research note")
    page.keyboard.press("Escape")
    for name in ("US 1000", "FR 600", "ITA 5", "NLD 5", "BEL 5"):
        ask("Top 3 by P/E in " + name)
        expect(loc(".view-name")).to_contain_text(name)
        expect(loc(".factor-table tbody tr")).to_have_count(3)
    ask("Top 3 by dividend yield in ITA5")
    expect(loc(".factor-table")).to_contain_text("VISTA.MI")
    expect(loc(".factor-table")).not_to_contain_text("LUMEN.MI")
    ask("Top 5 by Piotroski F-score in ITA 5")
    expect(loc(".factor-table")).to_contain_text("4 / 5 members")
    expect(loc("[data-score]").first).to_contain_text("9 / 9")
    shot("test-factors")
    loc("[data-score]").first.click()
    expect(loc(".factor-checks>div")).to_have_count(9)
    expect(loc(".factor-checks")).to_contain_text("2026-03-05")
    shot("test-scorecard")
    page.keyboard.press("Escape")
    loc("[data-missing]").first.click()
    expect(loc(".factor-checks")).to_contain_text("Unknown")
    page.keyboard.press("Escape")
    ask("Piotroski F-score for LUMEN.MI")
    expect(loc(".factor-checks>div")).to_have_count(9)
    page.keyboard.press("Escape")
    for name, suffix in (("ITA 5", "MI"), ("NLD 5", "AS"), ("BEL 5", "BR")):
        ask("Show me 2 longs in " + name)
        expect(loc(".view-name")).to_contain_text(name)
        expect(loc(".stock-row")).to_have_count(2)
        assert (
            loc(".stock-row").first.get_attribute("data-stock").endswith("." + suffix)
        )
    ask("Show us 2 longs in ITA 5")
    expect(loc(".view-name")).to_contain_text("ITA 5")
    ask("Top 3 by ROE in ITA 100")
    expect(loc("#alert")).to_contain_text("No saved Universe")
    ask("Show me 2 longs in ITA 5 and FR 600")
    expect(loc("#alert")).to_contain_text("Choose one Universe")
    page.reload()
    loc(".view-open").filter(has_text="ITA 5 · Piotroski").first.click()
    expect(loc("[data-score]")).to_have_count(4)
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
    shot("test-mobile-factors")
    assert not problems, problems
    print(
        "PASS five local Universes, F-score evidence, outliers, gap-only preview, market isolation, saved screens and mobile"
    )


if __name__ == "__main__":
    exe = Path(sys.argv[1]).resolve()
    proof = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)
        env = dict(HOME=d, PATH=os.getenv("PATH", ""), CWF_NO_QUOTES="1")
        demo["fixture"](path, exe, env)
        proc = subprocess.Popen(
            [exe, "--desktop", "--port", "0", "--no-browser"],
            cwd=d,
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            proc.stdout.readline()
            url = proc.stdout.readline().strip()
            with sync_playwright() as pw:
                br = pw.chromium.launch(headless=True)
                page = br.new_page(viewport={"width": 1366, "height": 805})
                try:
                    exercise(page, url, path, proof)
                except Exception:
                    if proof:
                        page.screenshot(path=str(proof / "test-universe-error.png"))
                    raise
                finally:
                    br.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
