"""Exercise the actual desktop binary in an empty account with no paid transport."""

import json
import os
import runpy
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright


def block(kind, interval="1D"):
    return dict(
        kind=kind,
        area="us",
        count=5,
        days=21,
        symbols=["AAPL.US"],
        interval=interval,
        width="full",
        appraisal=False,
    )


def run(browser, exe, folder, photos):
    isolated = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("SLMAR_QUANT_", "EODHD_", "CWF_", "OPENROUTER_"))
    }
    isolated.update(
        CWF_NO_QUOTES="1", HOME=str(folder), CWF_HOME=str(folder), SLMAR_QUANT_HOME=str(folder)
    )
    proc = subprocess.Popen(
        [exe, "--desktop", "--no-browser", "--port", "0"],
        env=isolated,
        cwd=folder,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        proc.stdout.readline()
        address = proc.stdout.readline().strip()
        assert address.startswith("http://127.0.0.1:")
        origin = address.split("/#")[0]
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        page.set_default_timeout(6500)
        errors = []
        calls = []
        data = []
        reads = []
        local_models = []
        local_status = {"state": "missing", "queued": 0}
        page.on("pageerror", lambda e: errors.append(type(e).__name__))

        def isolate(route):
            r = route.request
            if not r.url.startswith(origin + "/"):
                errors.append("Unexpected off-device request")
                return route.abort()
            if r.url.endswith("/api/models"):
                return route.fulfill(json=local_models)
            if r.url.endswith("/api/llm_status"):
                assert set(r.post_data_json) == {"model"}
                return route.fulfill(json=local_status)
            if r.url.endswith("/api/market_read"):
                reads.append(r.post_data_json)
                return route.fulfill(
                    json={
                        "title": "Top 5 by market cap",
                        "scope": "Paris (.PA) listings, regardless of headquarters",
                        "name": "stock_screener",
                        "unit": "EUR",
                        "note": "Test data",
                        "retrieved": "2026-01-08 10:00 UTC",
                        "columns": ["Company", "Market cap", "Sector"],
                        "rows": [
                            {
                                "ticker": f"EX{i}.PA",
                                "cells": [
                                    f"Example {i}",
                                    (10 - i) * 10**9,
                                    "Industrials",
                                ],
                            }
                            for i in range(1, 6)
                        ],
                    }
                )
            if r.url.endswith("/api/market_plan") and r.post_data_json.get("confirmed"):
                return route.fulfill(
                    status=400, json={"error": "No paid planner calls in this test"}
                )
            if r.url.endswith("/api/data"):
                data.append(1)
                return route.abort()
            if r.url.endswith("/api/view_coder") and r.post_data_json["confirmed"]:
                calls.append(r.post_data_json["model"])
                if len(calls) > 1:
                    return route.fulfill(
                        status=400, json={"error": "Fixture interrupted."}
                    )
                return route.fulfill(
                    json={
                        "message": "",
                        "program": {
                            "name": "Two horizons",
                            "blocks": [
                                block("candles"),
                                block("candles", "1W"),
                                block("news"),
                            ],
                        },
                    }
                )
            return route.continue_()

        def shot(name):
            if photos:
                page.screenshot(path=str(photos / ("byok-" + name + ".png")))

        page.route("**/*", isolate)
        page.goto(address)
        el = page.locator

        def button(name):
            return el('[data-act="' + name + '"]').first

        def save_key(provider, value):
            box = el('[data-provider="' + provider + '"]')
            box.locator("input").fill(value)
            box.locator('[data-act="keySave"]').click()
            expect(box.locator("small.pos")).to_have_text("Key found")

        expect(el(".launch-pad")).to_be_visible()
        expect(el(".coder-trigger")).to_be_visible()
        expect(el("#llmStatus")).to_have_attribute("data-state", "missing")
        el("#llmStatus").click()
        expect(el("#llmPanel .llmState")).to_have_text("No model")
        for state, queued, label in [
            ("standby", 0, "Standby"),
            ("loaded", 3, "Busy"),
            ("offline", 0, "Offline"),
            ("unknown", 0, "Unknown"),
            ("missing", 0, "No model"),
        ]:
            local_status.update(state=state, queued=queued)
            el("#llmPanel .llmCheck").click()
            expect(el("#llmStatus b")).to_have_text(label)
            expect(el("#llmPanel .llmQueue")).to_have_text(
                "1 active · 2 waiting" if queued else "Idle"
            )
        page.keyboard.press("Escape")
        expect(el("#llmPanel")).to_have_count(0)
        expect(el("#llmStatus")).to_be_focused()
        assert not data and not calls
        print("PASS local model status, queue, retry and keyboard close", flush=True)
        shot("start")
        el(".launch-pad [data-act=setup]").click()
        expect(el(".provider-list")).to_be_visible()
        expect(el("dialog a[rel~=sponsored]")).to_have_count(1)
        for width, height in [(1366, 768), (390, 844), (320, 640)]:
            page.set_viewport_size({"width": width, "height": height})
            page.mouse.move(1, 1)
            shot("setup-" + str(width))
            assert el("dialog").evaluate("n=>n.scrollWidth<=n.clientWidth+1"), width
        page.set_viewport_size({"width": 1366, "height": 768})
        k = el('[data-provider="eodhd"] input')
        k.fill("invalid key")
        el('[data-act="keySave"][data-id="eodhd"]').click()
        expect(el("#problem")).to_be_visible()
        assert not (folder / "eodhd.key").exists() and k.input_value() == ""
        market = "fixture-market-value"
        coder = "sk-" + "or-" + "fictional-input-only-1"
        el('[data-provider="openrouter"] input').fill(coder)
        save_key("eodhd", market)
        assert el('[data-provider="openrouter"] input').input_value() == coder
        save_key("openrouter", coder)
        for name, value in [("eodhd", market), ("openrouter", coder)]:
            path = folder / (name + ".key")
            assert (
                path.stat().st_mode & 0o777 == 0o600
                and path.read_text().strip() == value
            )
        assert not data and not calls
        print(
            "PASS blank desktop, optional setup, private keys, mobile fit and no provider calls",
            flush=True,
        )
        page.reload()
        expect(el("#connection")).to_contain_text("Import data")
        prompt = el("#compose textarea")
        for wording in (
            "the 5 biggest french cap",
            "What are the five largest French companies by market capitalization?",
            "Les 5 plus grosses capitalisations françaises",
        ):
            prompt.fill(wording)
            prompt.press("Enter")
            expect(el("#market-run")).to_be_visible()
            expect(el(".market-answer")).to_contain_text("Paris (.PA)")
            expect(el(".market-answer pre")).to_contain_text(
                "market_capitalization.desc"
            )
            expect(el(".market-answer")).to_contain_text("5 estimated API credits")
            button("close").click()
            assert not reads and not calls and not data
        prompt.fill("What was French inflation in 2023?")
        button("askMarket").click()
        expect(el("#plan-market")).to_be_visible()
        expect(el(".market-answer")).to_contain_text("One paid model request")
        button("close").click()
        assert not reads and not data
        prompt.fill("the 5 biggest french cap")
        prompt.press("Enter")
        expect(el("#market-run")).to_be_visible()
        shot("market-review")
        el("#market-run").click()
        expect(el(".market-symbol")).to_have_count(5)
        expect(el(".market-scroll")).to_contain_text("9.00 B")
        expect(el(".market-answer")).to_contain_text("EUR")
        assert len(reads) == 1 and reads[0]["confirmed"] and reads[0]["units"] == 5
        assert reads[0]["query"]["subject"] == "PA" and reads[0]["query"]["limit"] == 5
        for width, height in [(1366, 768), (390, 844), (320, 640)]:
            page.set_viewport_size({"width": width, "height": height})
            shot("market-results-" + str(width))
            assert el(".market-scroll").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
            assert el("dialog").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
        page.set_viewport_size({"width": 1366, "height": 768})
        button("close").click()
        print(
            "PASS French and English market-cap routing, exact lookup, cost and hosted approval, mobile results",
            flush=True,
        )
        prompt.fill("AF.PA")
        prompt.press("Enter")
        expect(el("#kind")).to_have_value("prices")
        assert not data
        button("close").click()
        sample = runpy.run_path(
            str(Path(__file__).resolve().parents[2] / "examples/build_preview.py")
        )
        _, _, bars = next(sample["price_samples"]())
        tape = {"date": bars[-1][0], "close": bars[-1][1]}
        with sqlite3.connect(folder / "views.sqlite") as db:
            db.execute(
                "INSERT INTO cache VALUES(?,?,?,?)",
                (
                    "prices",
                    "AAPL.US",
                    tape["date"],
                    json.dumps({"bars": bars, "tape": tape}),
                ),
            )
        prompt.fill("Create a daily and weekly AAPL.US chart with the latest news")
        el(".coder-trigger").click()
        expect(el(".coder-review")).to_be_visible()
        expect(el(".coder-review")).to_contain_text("One paid request")
        shot("review")
        button("close").click()
        assert not calls and not data
        el(".coder-trigger").click()
        el("#cloud-model").select_option("openai/gpt-5.4-mini")
        el("#confirm-coder").click()
        expect(el("#freeze-view")).to_be_visible()
        expect(el(".view-block")).to_have_count(0)
        el("#freeze-view").click()
        expect(el(".view-block")).to_have_count(3)
        expect(el(".tv-slot")).to_have_count(2)
        expect(el(".tv-slot canvas").first).to_be_visible()
        expect(el("[data-grain]").nth(0)).to_have_value("1D")
        expect(el("[data-grain]").nth(1)).to_have_value("1W")
        expect(el(".block-chart-head .ohlc").first).to_contain_text(tape["date"])
        page.mouse.move(2, 2)
        shot("sample-layout")
        card = el('.view-block[data-index="0"]')
        initial = card.bounding_box()
        old_canvas = card.locator(".tv-slot canvas").first.element_handle()
        card.locator("[data-act=expandBlock]").click()
        expanded = el("dialog.expanded-chart .tv-slot")
        expect(expanded).to_be_visible()
        assert expanded.bounding_box()["height"] > 500
        shot("expanded")
        page.keyboard.press("Escape")
        expect(el("dialog.expanded-chart")).to_have_count(0)
        assert old_canvas.evaluate("n=>n.isConnected")
        assert abs(card.bounding_box()["height"] - initial["height"]) <= 1
        print(
            "PASS expand and restore the same chart without saving a resize", flush=True
        )
        assert calls == ["openai/gpt-5.4-mini"] and not data
        assert not errors, errors[:2]
        print(
            "PASS local preview and cancellation, one simulated remote build with selected model",
            flush=True,
        )
        prompt.fill("Add fundamentals below the latest headlines")
        el(".coder-trigger").click()
        expect(el(".coder-review details")).to_contain_text("3 blocks")
        expect(el("#cloud-model")).to_have_value("openai/gpt-5.4-mini")
        el("#confirm-coder").click()
        expect(el(".answer")).to_contain_text("Fixture interrupted")
        expect(el(".view-block")).to_have_count(3)
        assert len(calls) == 2 and not data
        page.reload()
        el("#viewList .view-entry").first.click()
        expect(el(".view-block")).to_have_count(3)
        expect(el(".tv-slot")).to_have_count(2)
        assert len(calls) == 2 and not data
        with sqlite3.connect(folder / "views.sqlite") as db:
            dump = "".join(db.iterdump())
        stored = page.evaluate("JSON.stringify([localStorage,sessionStorage])")
        for value in (market, coder):
            assert all(value not in text for text in [dump, stored, page.content()])
        el("#status").click()
        el("dialog [data-act=setup]").click()
        page.on("dialog", lambda d: d.accept())
        el('[data-act="keyForget"][data-id="openrouter"]').click()
        expect(el('[data-provider="openrouter"] input')).to_be_visible()
        assert (
            not (folder / "openrouter.key").exists() and (folder / "eodhd.key").exists()
        )
        assert not data and not errors, errors[:2]
        print(
            "PASS failed edit, saved View reload, no secrets in browser or database, separate key removal",
            flush=True,
        )
        button("close").click()
        prompt.fill("top 5 French market caps")
        prompt.press("Enter")
        el("#market-run").click()
        el("#market-save").click()
        expect(el('[data-kind="watchlist"]')).to_have_count(1)
        expect(el('[data-kind="candles"]')).to_have_count(1)
        expect(el('[data-kind="note"]')).to_have_count(1)
        el("[data-act=rerunQuery]").click()
        expect(el(".market-answer")).to_contain_text("Saved query")
        expect(el(".market-question")).to_contain_text("top 5 French market caps")
        button("close").click()
        assert not data and not errors and len(reads) == 2
        print(
            "PASS save screener response as linked watchlist without a data purchase",
            flush=True,
        )
        # Hold a single simulated Ollama request. The status route must
        # only update the progress label, never submit the question again.
        local_models.append("queue-test:8b")
        page.reload()
        expect(prompt).to_be_visible()
        page.evaluate("""() => {
          const real = window.fetch;
          const state = window.waitTest = {sent: 0, aborted: 0, polling: 0, ahead: 1};
          window.fetch = (url, opts) => {
            if (url === "/api/model_status") {
              state.polling++;
              if (JSON.parse(opts.body).ticket !== state.ticket) throw Error("wrong ticket");
              return Promise.resolve(Response.json({ahead:state.ahead,active:"the market summary"}));
            }
            if (url === "/api/market_plan" && JSON.parse(opts.body).model === "queue-test:8b") {
              state.sent++;
              state.ticket = JSON.parse(opts.body).ticket;
              return new Promise((ok, no) => {
                const cancel = () => {
                  document.documentElement.dataset.aborted = String(++state.aborted);
                  no(new DOMException("Cancelled","AbortError"));
                };
                opts.signal.addEventListener("abort", cancel, {once:true});
                state.finish = () => {
                  opts.signal.removeEventListener("abort", cancel);
                  ok(Response.json({name:"get_macro_indicator",title:"Inflation",scope:"FRA",
                    query:{tool:"macro",subject:"FRA"},args:{country:"FRA"},units:10}));
                };
              });
            }
            return real(url,opts);
          };
        }""")
        question = "What was French inflation in 2023?"
        prompt.fill(question)
        prompt.press("Enter")
        expect(el("#market-planning")).to_contain_text("next after the market summary")
        shot("waiting")
        page.keyboard.press("Escape")
        expect(el("html")).to_have_attribute("data-aborted", "1")
        expect(prompt).to_have_value(question)
        prompt.press("Enter")
        expect(el("#market-planning")).to_contain_text("Queued")
        page.evaluate("waitTest.ahead=0")
        expect(el("#market-planning")).to_contain_text(
            "Preparing your lookup with queue-test:8b"
        )
        page.evaluate("waitTest.finish()")
        expect(el("#market-run")).to_be_visible()
        assert page.evaluate(
            "waitTest.sent === 2 && waitTest.aborted === 1 && waitTest.polling >= 3"
        )
        assert len(reads) == 2 and len(calls) == 2 and not data and not errors
        button("close").click()
        print(
            "PASS waiting, cancellation, draft retention and one submission per user action without billing",
            flush=True,
        )
        # Replace just the model proposal and the paid read. Use the actual
        # Rust planner to generate the venue, range and provider request.
        page.reload()
        expect(prompt).to_be_visible()
        yield_plan = {}

        def yield_proposal(route):
            query = {
                "tool": "screen",
                "subject": "US",
                "limit": 5,
                "metric": "dividend_yield",
                "direction": "desc",
                "filters": [{"field": "sector", "op": "=", "value": "Technology"}],
            }
            response = route.fetch(post_data=json.dumps({"query": query}))
            yield_plan.update(response.json())
            route.fulfill(response=response)

        def yield_read(route):
            reads.append(route.request.post_data_json)
            route.fulfill(
                json={
                    "title": yield_plan["title"],
                    "scope": yield_plan["scope"],
                    "name": "stock_screener",
                    "unit": "%",
                    "retrieved": "2026-01-08 10:00 UTC",
                    "note": "Test data. Payments have not been independently checked.",
                    "columns": ["Company", "Dividend yield", "Sector"],
                    "rows": [
                        {
                            "ticker": f"EX{i}.US",
                            "cells": [f"Technology company {i}", v, "Technology"],
                        }
                        for i, v in enumerate([5, 4.77, 3.2, 1.4, 0.34], 1)
                    ],
                }
            )

        page.route("**/api/market_plan", yield_proposal)
        page.route("**/api/market_read", yield_read)
        prompt.fill("Which five US technology stocks have the highest dividend yield?")
        prompt.press("Enter")
        expect(el("#market-run")).to_be_visible()
        criteria = el(".market-criteria").inner_text()
        assert all(
            t in criteria
            for t in ["NYSE and Nasdaq", "above 0%", "below 15%", "Technology"]
        )
        assert len(reads) == 2 and yield_plan["args"]["limit"] == 25
        assert ["dividend_yield", "<", 0.15] in yield_plan["args"]["filters"]
        shot("yield-review")
        el("#market-run").click()
        expect(el(".market-symbol")).to_have_count(5)
        expect(el(".market-criteria")).to_have_text(criteria)
        expect(el(".market-scroll strong")).to_have_text(
            ["5.00%", "4.77%", "3.20%", "1.40%", "0.34%"]
        )
        assert len(reads) == 3 and reads[-1] == dict(
            query=yield_plan["query"], units=5, confirmed=True
        )
        for width, height in [(1366, 768), (390, 844), (320, 640)]:
            page.set_viewport_size({"width": width, "height": height})
            expect(el(".market-sector").first).to_be_hidden()
            expect(el(".market-ranks th").last).to_be_hidden()
            expect(el(".market-scroll strong").last).to_be_in_viewport()
            shot("yield-" + str(width))
            assert el(".market-scroll").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
            assert el("dialog").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
        assert not errors and not data and len(calls) == 2
        page.set_viewport_size({"width": 1366, "height": 768})
        button("close").click()
        print(
            "PASS dividend yield criteria, percent display, mobile table and one approved read",
            flush=True,
        )
        el("#status").click()
        button("quitCwf").click()
        expect(el("h1")).to_have_text("CWF closed")
        assert proc.wait(timeout=8) == 0
        print("PASS confirmed desktop quit stops just this process", flush=True)
        page.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


if __name__ == "__main__":
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
        br = pw.chromium.launch(headless=True)
        run(
            br,
            Path(sys.argv[1]).resolve(),
            Path(tmp),
            Path(sys.argv[2]) if len(sys.argv) > 2 else None,
        )
        br.close()
