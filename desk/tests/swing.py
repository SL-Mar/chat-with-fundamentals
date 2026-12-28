"""Offline desktop/mobile exercise of CWF using invented prices and a new private journal."""

import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[2]
fixture = runpy.run_path(str(root / "examples/try_cwf.py"))["fixture"]


def browse(exe, out=None):
    # Reopening Swing Hunter preserves its edits. Each size needs a fresh library.
    for w, h in [(1440, 900), (1280, 720), (390, 844)]:
        exercise(exe, out, w, h)


def exercise(exe, out, w, h):
    with tempfile.TemporaryDirectory() as temp:
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("SLMAR_QUANT_", "EODHD_", "CWF_", "OPENROUTER_"))
        }
        fixture(Path(temp), exe, env)
        process = subprocess.Popen(
            [exe, "--no-browser", "--port", "0"],
            env=env,
            text=True,
            stdout=subprocess.PIPE,
        )
        try:
            process.stdout.readline()
            url = process.stdout.readline().strip()
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                with browser.new_context(
                    viewport={"width": w, "height": h}, has_touch=w < 500
                ) as context:
                    page = context.new_page()
                    page.set_default_timeout(6000)
                    errors = []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.on(
                        "console",
                        lambda msg: (
                            errors.append(msg.text) if msg.type == "error" else None
                        ),
                    )
                    page.route(
                        "**/*",
                        lambda route: (
                            route.continue_()
                            if route.request.url.startswith(url.split("#")[0])
                            else route.abort()
                        ),
                    )

                    def capture(name):
                        page.wait_for_timeout(450)
                        if out:
                            page.screenshot(
                                path=str(Path(out) / (name + str(w) + ".png"))
                            )
                        assert page.evaluate(
                            "document.documentElement.scrollWidth<=innerWidth+1"
                        ), name
                        assert not errors, errors[:1]

                    page.goto(url)
                    assert page.locator("html").get_attribute("lang") == "en"

                    def sidebar():
                        if w < 951:
                            page.locator("#railShow").click()

                    def action(a, i=None):
                        sel = "[data-act=" + a + "]"
                        if i is not None:
                            sel += '[data-id="' + str(i) + '"]'
                        return page.locator(sel).first

                    def fit(name):
                        if w > 950:
                            metrics = page.evaluate(
                                "Object.fromEntries(['#main','#canvas','.artifacts','.analysis-side','.baskets .scroll'].flatMap(s=>Array.from(document.querySelectorAll(s),(n,i)=>[s+i,[n.scrollHeight-n.clientHeight,n.scrollWidth-n.clientWidth]])))"
                            )
                            print("fit", name, w, metrics, flush=True)
                            assert all(max(v) <= 1 for v in metrics.values()), metrics

                    page.locator("#compose").wait_for()
                    capture("home")
                    action("idea", 0).click()
                    page.locator(".rank-table").wait_for()
                    assert page.locator(".stock-row").count() == 5
                    assert page.locator(".stock-row .candles").count() == 5
                    assert page.locator(".stock-row .mini-level").count() > 0
                    assert page.locator(".stock-row .headline").count() == 5
                    assert page.locator(".stock-row .fund-grid").count() == 5
                    capture("swing")
                    fit("swing")
                    action("why").click()
                    assert "Selected" in page.locator("#trace").inner_text()
                    page.locator("#auditTicker").fill("VISTA.US")
                    assert "22 closes" in page.locator("#trace").inner_text()
                    capture("audit")
                    action("close").click()
                    if w > 950:
                        page.locator(".block-top").click(
                            button="right", position={"x": 110, "y": 14}
                        )
                    else:
                        action("blockPicker").click()
                    action("pickBlock", "candles").click()
                    page.locator("#bSymbol").fill("")
                    page.locator("#bInterval").select_option("1W")
                    action("commitBlock").click()
                    page.locator(".tv-slot canvas").first.wait_for()
                    assert page.locator("[data-grain]").input_value() == "1W"
                    study = page.locator("[data-kind=candles] .zones[data-count]")
                    study.wait_for()
                    page.locator("[data-kind=candles] [data-study=profile][data-peak]").wait_for()
                    assert "1W" in study.get_attribute("title")
                    page.locator(".stock-row").nth(1).locator(".ticker").click()
                    page.locator(".tv-slot canvas").first.wait_for()
                    assert (
                        page.locator(".stock-row")
                        .nth(1)
                        .locator(".ticker")
                        .inner_text()
                        in page.locator("[data-kind=candles] .binding").inner_text()
                    )
                    page.locator("[data-grain]").select_option("1D")
                    page.locator('[data-kind=candles] .zones[title^="1D"]').wait_for()
                    assert int(study.get_attribute("data-count")) > 0
                    if w > 950:
                        page.locator("[data-kind=candles] .handle").drag_to(
                            page.locator("[data-kind=longs] .block-top")
                        )
                    else:
                        page.locator("[data-kind=candles] .handle").click()
                        action("moveUp").click()
                    page.locator('[data-index="0"][data-kind=candles]').wait_for()
                    page.locator(".tv-slot canvas").first.wait_for()
                    page.locator("#canvas").evaluate("(e)=>e.scrollTop=0")
                    capture("linked")
                    assert page.locator(".view-block").evaluate_all(
                        "nodes => nodes.every(n => n.scrollHeight <= n.clientHeight + 1)"
                    ), "A block clips its content"
                    page.reload()
                    page.locator("#compose").wait_for()
                    sidebar()
                    page.locator("#viewList [data-act=view]").last.click()
                    page.locator('[data-index="0"][data-kind=candles]').wait_for()
                    assert page.locator("[data-grain]").input_value() == "1D"
                    sidebar()
                    page.locator("[data-nav=home]").click()
                    action("idea", 0).click()
                    page.locator('[data-index="0"][data-kind=candles]').wait_for()
                    assert page.locator(".view-name").inner_text() == "Swing Hunter"
                    assert page.locator("#viewList .view-open").count() == 1
                    sidebar()
                    page.locator("[data-nav=brief]").click()
                    page.locator(".market.active").wait_for()
                    page.locator("[data-act=area][data-id=fr]").first.click()
                    capture("brief")
                    fit("brief")
                    page.locator("[data-act=briefView][data-id=heatmap]").click()
                    page.locator('[data-act=lookback][data-id="2"]').click()
                    assert page.locator(".tiles [data-act=sector]").count() == 6
                    page.locator(".tiles [data-act=sector]").first.click()
                    assert page.locator(".stocks .tile").count() == 2
                    capture("heatmap")
                    page.locator("[data-act=briefView][data-id=macro]").click()
                    assert page.locator(".rate-cards article").count() == 4
                    assert "+30.0 bp" in page.locator(".rate-cards").inner_text()
                    capture("macro")
                    page.locator("[data-act=briefView][data-id=picks]").click()
                    page.locator(".baskets [data-act=ticker]").first.click()
                    page.locator("#chart canvas").first.wait_for()

                    page.mouse.move(2, 2)
                    capture("company")
                    fit("company")
                    action("artifact", "sim").click()
                    page.locator("#fan svg").wait_for()
                    page.locator('[data-act=mc][data-id="3"]').click()
                    page.locator("#fan").get_by_text("Median at D+3").wait_for()
                    assert page.locator(".mc-counts b").count() == 3
                    if out:
                        page.locator(".simulation").screenshot(
                            path=str(Path(out) / ("simulation" + str(w) + ".png"))
                        )
                    action("artifact", "chart").click()
                    page.locator("#chart canvas").first.wait_for()
                    for k in ("20", "50", "levels", "vol"):
                        toggle = page.locator(f'[data-study="{k}"]')
                        toggle.click()
                        assert toggle.get_attribute("aria-pressed") == "false"
                        toggle.click()
                    page.locator('[data-period="63"]').click()
                    page.locator("[data-expand]").click()
                    assert page.locator(".enlarged").count() == 1
                    capture("wide")
                    page.keyboard.press("Escape")
                    page.locator("[data-act=askIdea]").first.click()

                    page.locator("#thread article").wait_for()
                    assert (
                        "invalidation"
                        in page.locator("#thread .prompt").inner_text().lower()
                    )
                    assert "No model" in page.locator("#thread").inner_text()
                    page.locator(".track-price").click()
                    page.locator(".alert-layer.placing").click(position={"x": 85, "y": 55})
                    page.locator(".alert-tag").first.wait_for()
                    assert page.locator("#research").is_hidden()
                    capture("chart-alert")
                    sidebar()
                    page.locator("[data-nav=journal]").click()
                    action("journalTab", "review").click()
                    page.locator("#review .review-group").first.wait_for()
                    page.locator('[data-act=review][data-id="2"]').click()
                    page.locator("#review").get_by_text(
                        "1 complete at D+2", exact=False
                    ).first.wait_for()
                    assert page.locator(".review-group details").count() == 4
                    page.locator("#review").scroll_into_view_if_needed()
                    capture("review")
                    if w == 1440:
                        action("newView").first.click()
                        field = page.locator("#compose textarea")

                        def request_view(text):
                            field.fill(text)
                            field.press("Enter")

                        request_view(
                            "Show the five strongest US momentum stocks with candles, financials and news."
                        )
                        page.locator(".rank-table").wait_for()
                        assert page.locator(".stock-row").count() == 5
                        assert field.input_value() == ""
                        request_view("Add a weekly chart linked to the selected stock.")
                        page.locator(".tv-slot canvas").first.wait_for()
                        assert page.locator("[data-grain]").input_value() == "1W"
                        assert page.locator(".stock-row").count() == 5
                        page.locator("[data-kind=candles] [data-act=attach]").click()
                        reading = page.locator(".chart-reading")
                        reading.wait_for()
                        weekly = reading.inner_text()
                        assert "Last 5 bars" in weekly and "Previous 5" in weekly
                        assert "Ollama" in page.locator(".appraisal p").inner_text()
                        page.locator("[data-grain]").select_option("1D")
                        page.wait_for_function(
                            "prior => { const r = document.querySelector('.chart-reading'); return r && r.innerText !== prior }",
                            arg=weekly,
                        )
                        assert "prior 10-close range" in reading.inner_text()
                        action("newView").first.click()
                        request_view("Monitor EUR/USD, GBP/USD and macro yields.")
                        page.locator(".fx-item").first.wait_for()
                        assert page.locator(".fx-item").count() == 2
                        assert page.locator("[data-kind=macro]").count() == 1
                        request_view(
                            "Keep the current dashboard and add a blank note for my trading thesis."
                        )
                        page.locator("[data-memo]").wait_for()
                        assert page.locator("[data-memo]").input_value() == ""
                        assert page.locator(".fx-item").count() == 2
                        assert page.locator("[data-kind=macro]").count() == 1
                        action("newView").first.click()
                        request_view(
                            "Show the five best swing stocks with a custom yield filter."
                        )
                        page.locator(".answer").get_by_text(
                            "No View model is active. Choose + Block", exact=False
                        ).wait_for()
                        assert page.locator(".view-block").count() == 0
                    page.close()
                    print(
                        "PASS CWF synthetic candles, journal access and deterministic response",
                        w,
                    )
                browser.close()
        finally:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    browse(
        (
            sys.argv[1]
            if len(sys.argv) > 1
            else root / "target/release/chat-with-fundamentals"
        ),
        sys.argv[2] if len(sys.argv) > 2 else None,
    )
