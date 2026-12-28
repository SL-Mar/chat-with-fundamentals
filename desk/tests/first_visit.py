"""Offline desktop and phone acceptance checks for the GitHub sample and personal lists."""

import json
import runpy
import sqlite3
import sys
import tempfile
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[2]
demo = runpy.run_path(str(root / "examples/build_preview.py"))
example = root / "docs/try-cwf.html"
actors = [c + ".US" for c, _ in demo["NAMES"]]
date = demo["SESSION"]
photos = Path(sys.argv[2]) if len(sys.argv) > 2 else None


def photo(page, name):
    if photos:
        page.screenshot(path=str(photos / (name + ".png")), full_page=True)


def fit(page, selector):
    size = page.locator(selector).evaluate(
        "e=>[e.scrollWidth-e.clientWidth,e.scrollHeight-e.clientHeight]"
    )
    assert size[0] <= 1, (selector, size)
    return size[1]


def browser_sample(br):
    for w, h in [(1366, 768), (390, 844), (320, 640), (820, 820), (1024, 768)]:
        page = br.new_page(
            viewport={"width": w, "height": h},
            device_scale_factor=1.5 if w == 1366 else 1,
            offline=True,
        )
        page.set_default_timeout(4500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "request",
            lambda r: (
                errors.append("Unexpected network request")
                if not r.url.startswith("file:")
                else None
            ),
        )
        page.goto(example.as_uri())
        page.locator(".replay .stock").nth(4).wait_for()
        photo(page, "standalone-" + str(w))
        if w >= 1000:
            assert fit(page, "html") <= 1
        for direction in ["longs", "shorts"]:
            page.locator('[data-value="' + direction + '"]').click()
            for days in [5, 21]:
                page.locator('[data-value="' + str(days) + '"]').click()
                for s in ["html", ".list", ".detail", ".controls", ".switches"]:
                    fit(page, s)
                assert page.locator(".replay .stock").count() == 5
                page.locator(".replay .stock").nth(2).click()
                sym = page.locator(
                    ".stock[aria-pressed=true] .symbol strong"
                ).inner_text()
                assert sym == page.locator(".stock-head strong").inner_text()
                assert page.locator(".daily rect").count() == 80
        page.locator(".daily").focus()
        before = page.locator(".readout").inner_text()
        page.keyboard.press("ArrowLeft")
        assert page.locator(".readout").inner_text() != before
        page.locator('[data-value="audit"]').click()
        page.locator(".verdict select").select_option("LIRIO.US")
        assert "Median volume below" in page.locator(".verdict").inner_text()
        assert page.locator(".audit-grid > div").count() == 6
        photo(page, "excluded-" + str(w))
        page.locator('[data-value="chart"]').click()
        assert "Outside list" in page.locator(".levels").inner_text()
        assert page.locator(".stock-head strong").inner_text() == "LIRIO.US"
        assert not errors, errors[:1]
        assert page.locator("a.partner[rel~=sponsored]").count() == 1
        assert "commission" in page.locator(".sponsor").inner_text()
        page.close()
        print(
            "PASS offline HTML, both sides, both lookbacks, charts, excluded symbol, width",
            w,
        )


def product(exe, br, w, h):
    with tempfile.TemporaryDirectory(prefix="cwf-first-run-") as directory:
        folder = Path(directory)
        env = demo["sample_env"](folder)
        del env["CWF_EXAMPLE"]
        env["CWF_NO_QUOTES"] = "1"
        p = subprocess.Popen(
            [exe, "--no-browser", "--port", "0"],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            p.stdout.readline()
            url = p.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:")
            errors = []
            imports = []
            fake = {
                code
                + ".US": {"bars": bars, "tape": {"date": date, "close": bars[-1][1]}}
                for code, _, bars in demo["price_samples"]()
            }
            page = br.new_page(viewport={"width": w, "height": h})
            page.set_default_timeout(7000)
            page.on("pageerror", lambda e: errors.append(str(e)))

            def route(r):
                req = r.request
                if not req.url.startswith(url.split("#")[0]):
                    errors.append("External request")
                    return r.abort()
                if urlsplit(req.url).path != "/api/data":
                    return r.continue_()
                body = req.post_data_json
                assert (
                    body["confirmed"]
                    and body["units"] == 1
                    and body["cache"]
                    and body["action"] == "prices"
                    and body["key"] == "offline_test"
                )
                sym = body["target"]
                imports.append(sym)
                if len(imports) == 3:
                    return r.fulfill(status=400, json={"error": "Fixture interrupted"})
                with sqlite3.connect(folder / "views.sqlite") as db:
                    db.execute(
                        "INSERT OR REPLACE INTO cache VALUES(?,?,?,?)",
                        ("prices", sym, date, json.dumps(fake[sym])),
                    )
                return r.fulfill(json=fake[sym])

            page.route("**/*", route)
            page.goto(url)

            def action(a):
                return page.locator('[data-act="' + a + '"]').first

            action("openPreview").wait_for()
            photo(page, "welcome-" + str(w))
            fit(page, "html")
            action("openPreview").click()
            page.locator(".daily").wait_for()
            photo(page, "in-app-" + str(w))
            fit(page, "dialog")
            assert not imports
            page.locator(".replay .begin").click()
            assert page.locator("#bScope").input_value() == "list"
            assert page.locator("#viewList .view-entry").count() == 0
            page.locator("#listNames").fill("AAPL, MC.PA")
            action("commitBlock").click()
            page.locator("#problem").wait_for()
            assert "one market" in page.locator("#problem").inner_text()
            page.locator("#listNames").fill(", ".join(actors + [actors[1]]))
            photo(page, "make-list-" + str(w))
            action("commitBlock").click()
            action("listPrices").wait_for()
            assert not imports
            assert "16" in action("listPrices").inner_text()
            action("listPrices").click()
            assert "16 credits" in page.locator("#runPurchase").inner_text()
            assert page.locator("dialog a[rel~=sponsored]").count() == 1
            photo(page, "review-" + str(w))
            action("close").click()
            assert not imports
            action("listPrices").click()
            page.locator("#listKey").fill("offline_test")
            page.locator("#runPurchase").click()
            page.locator("#problem").wait_for()
            assert "interrupted" in page.locator("#problem").inner_text()
            assert len(imports) == 3
            assert page.locator("#listKey").input_value() == ""
            action("close").click()
            assert "14" in action("listPrices").inner_text()
            action("listPrices").click()
            page.locator("#listKey").fill("offline_test")
            page.locator("#runPurchase").click()
            page.locator(".stock-row").nth(4).wait_for()
            assert imports == actors[:3] + actors[2:]
            photo(page, "ranked-" + str(w))
            assert page.locator(".stock-row").count() == 5
            fit(page, "html")
            fit(page, "#canvas")
            assert page.locator(".price-only .stock-row").count() == 5
            assert not page.locator(".stock-row [data-act=buy]").count()
            action("context").click()
            assert page.locator(".context-grid>div").count() == 5
            page.locator(".context-grid [data-act=buy]").first.click()
            assert "5 credits" in page.locator("#runPurchase").inner_text()
            action("close").click()
            assert len(imports) == 17
            action("changes").click()
            assert "Since the previous close" in page.locator("dialog").inner_text()
            photo(page, "changes-" + str(w))
            page.locator("dialog [data-act=why]").first.click()
            assert page.locator("#trace .checks>div").count() == 6
            assert "Personal list" in page.locator("dialog").inner_text()
            action("close").click()
            action("configure").click()
            page.locator("#bKind").select_option("shorts")
            page.locator("#bDays").select_option("5")
            action("commitBlock").click()
            page.locator(".view-block[data-kind=shorts] .stock-row").nth(4).wait_for()
            page.reload()
            page.locator("#compose").wait_for()
            page.locator(".resume-data b").wait_for()
            photo(page, "return-" + str(w))
            page.locator("#resumeView").click()
            page.locator(".view-block[data-kind=shorts] .stock-row").nth(4).wait_for()
            assert imports == actors[:3] + actors[2:]
            assert not errors, errors[:2]
            with sqlite3.connect(folder / "views.sqlite") as db:
                saved = db.execute("select program from views").fetchall()
                assert len(saved) == 1 and "offline_test" not in saved[0][0]
                block = json.loads(saved[0][0])["blocks"][0]
                assert block["symbols"] == actors and block["days"] == 5
            page.reload()
            page.locator("#compose textarea").fill(
                "Rank LUMEN.US, POLAR.US, BRISA.US for longs over 5 sessions"
            )
            page.locator("#compose .send").click()
            page.locator(".stock-row").first.wait_for()
            assert "3 of 3" in page.locator(".list-tools").inner_text()
            assert "5D return" in page.locator(".grid-head").text_content()
            page.reload()
            page.locator("#compose textarea").fill(
                "What are the 5 best candidates for swing trading in FR market tomorrow?"
            )
            page.locator("#compose .send").click()
            page.locator("#u-check").wait_for()
            assert "0 of 600 listings" in page.locator("#u-check").inner_text()
            assert "no constituents" in page.locator("#u-check").inner_text()
            assert page.locator("#u-history").count() == 0
            assert page.locator("#viewList .view-entry").count() == 2
            page.locator("#u-estimate").click()
            page.locator("#u-connect").wait_for()
            assert "14,601" in page.locator(".u-quote").inner_text()
            assert page.locator(".stock-row").count() == 0
            assert len(imports) == 17
            assert not errors, errors[:1]
            page.close()
            print(
                "PASS blank workspace, no archive, import consent and retry, list ranks, comparison, audit, reload",
                w,
            )
        finally:
            p.terminate()
            p.wait(timeout=10)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        browser_sample(browser)
        product(sys.argv[1], browser, 1366, 768)
        product(sys.argv[1], browser, 390, 844)
        browser.close()
