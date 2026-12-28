"""Exercise the Chat, briefing and manual Universes without keys or external requests."""

from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import time
from playwright.sync_api import sync_playwright, expect

fixture = runpy.run_path(
    str(Path(__file__).resolve().parents[2] / "examples/try_cwf.py")
)["fixture"]


def exercise(page, url, proof):
    loc = page.locator
    calls = []
    plans = []
    problems = []
    page.set_default_timeout(12000)
    page.on("pageerror", lambda e: problems.append(str(e)))

    def nav(name):
        if page.viewport_size["width"] < 951:
            loc("#railShow").click()
        loc(f"[data-nav={name}]").click()

    def shot(name):
        if proof:
            page.screenshot(path=str(proof / (name + ".png")))

    def request(r):
        if not r.request.url.startswith(url.split("#")[0]):
            return r.abort()
        endpoint = r.request.url.rsplit("/", 1)[1]
        if endpoint in ("data", "market_read", "view_coder") or (
            endpoint == "universes" and r.request.post_data_json["action"] == "start"
        ):
            problems.append(endpoint)
            return r.abort()
        if endpoint == "models":
            return r.fulfill(json=["fixture:8b"])
        if endpoint == "scan":
            plans.append(1)
            return r.fulfill(
                json={
                    "model": "fixture:8b",
                    "plan": dict(
                        supported=True,
                        side="long",
                        count=3,
                        sort="momentumPct",
                        descending=True,
                        filters=[dict(field="belowHighPct", op="lte", value=3)],
                    ),
                }
            )
        if endpoint == "pulse_summary":
            return r.fulfill(
                json=dict(
                    fr="Futures are higher.",
                    us="US market is mixed.",
                    model="fixture:8b",
                )
            )
        if endpoint != "pulse":
            return r.continue_()
        full = r.request.post_data_json["full"]
        calls.append(full)
        now = int(time.time())

        def session(s):
            return dict(open=False, next=now + 7200, close=now - 20, symbol=s)

        quotes = {
            s: dict(
                price=900 + len(calls),
                pct=1,
                series=[8, 9, 10],
                at=now,
                lag="As of",
                source="Test",
            )
            for s in ["FCE", "ES=F", "NQ=F", "XLF", "BZ=F", "EURUSD=X"]
        }
        return r.fulfill(
            json=dict(
                now=now,
                fr=session("FCE"),
                us=session("ES=F"),
                quotes=quotes,
                news=[
                    dict(
                        url="https://example.org",
                        title="Sample volatility headline",
                        flag="Volatility",
                        at=now,
                        source="Test",
                    )
                ],
            )
        )

    page.route("**/*", request)
    page.goto(url)
    expect(loc(".pulse-card")).to_have_count(2)
    expect(loc(".pulse-card").first).to_contain_text("CAC 40 futures")
    expect(loc(".pulse-card").last).to_contain_text("S&P 500 futures")
    expect(loc("[data-opens]").last).to_contain_text("Opens in")
    expect(loc(".brand .cwf-version")).to_have_text("v3.0")
    assert loc(".rail-logo").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
    first = loc(".pulse-value").first.inner_text()
    assert not loc("[data-nav=journal],#extras").count()
    shot("test-chat")
    nav("brief")
    expect(loc(".pulse-board .flagged")).to_contain_text("volatility")
    expect(loc(".pulse-board [data-region=us]")).to_contain_text("US market")
    assert (
        loc(".sector-item").count() == 11 and not loc(".brief-row,.scan-stock").count()
    )
    assert loc("#main").evaluate(
        "n=>n.scrollWidth<=n.clientWidth+1&&n.scrollHeight<=n.clientHeight+1"
    )
    shot("test-board")
    nav("home")
    expect(loc(".pulse-value").first).not_to_have_text(first)
    assert True in calls and calls.count(False) >= 2
    print(
        "PASS futures, countdown, re-entry refresh, US and FR text, ETF dashboard and risk headlines",
        flush=True,
    )
    nav("universes")
    expect(loc(".u-item")).to_have_count(2)
    expect(loc(".u-item").first).to_contain_text("US 1000")
    expect(loc(".u-item").last).to_contain_text("FR 600")
    loc("#create-universe").click()
    loc("#u-save").click()
    expect(loc(".u-item")).to_have_count(3)
    expect(loc(".u-item").last).to_contain_text("ITA 100")
    shot("test-universes")
    loc(".u-item[data-id^=it-] button[data-universe=update]").click()
    expect(loc(".u-quote")).to_contain_text("2,106")
    page.keyboard.press("Escape")
    expect(loc("[data-universe=open]")).to_have_count(0)
    loc("#u-all").click()
    for name in ("US 1000", "FR 600", "ITA 100"):
        expect(loc(".u-quote")).to_contain_text(name)
    page.keyboard.press("Escape")
    nav("scanner")
    loc("#scan-area").select_option("us")
    loc(".scan-stock").first.wait_for()
    f = loc("#scan-prompt input")
    f.fill("Three longs less than 3% off their highs")
    f.press("Enter")
    loc(".rule-editor summary").click()
    loc("#rule-add").click()
    expect(loc("[data-drop]")).to_have_count(2)
    loc("[data-drop]").last.click()
    threshold = loc("#rule-filters input")
    threshold.fill("4")
    threshold.press("Tab")
    expect(loc("#proposed-rules")).to_contain_text("≤ 4")
    loc("#freeze-name").fill("Breakouts")
    expect(loc("#freeze-scan")).to_be_enabled()
    shot("test-rules")
    loc("#freeze-scan").click()
    expect(loc("#scan-summary")).to_contain_text("≤ 4")
    loc("#scan-plot #chart").wait_for()
    shot("test-results")
    loc("#replay").click()
    loc("#run-replay").click()
    expect(loc(".replay")).to_contain_text("US monthly archive")
    expect(loc(".replay-metrics")).to_be_visible()
    shot("test-replay")
    page.keyboard.press("Escape")
    loc("#scan-refresh").click()
    loc("#inspect-pool").click()
    page.keyboard.press("Escape")
    page.reload()
    nav("scanner")
    loc("[data-saved='1']").click()
    expect(loc("#scan-summary")).to_contain_text("≤ 4")
    assert len(plans) == 1
    print(
        "PASS US 1000, FR 600, ITA 100 estimate, revised filters and replay with one proposal",
        flush=True,
    )
    page.set_viewport_size({"width": 390, "height": 844})
    loc("#railShow").click()
    expect(loc(".brand .cwf-version")).to_be_visible()
    assert loc(".rail-logo").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
    loc("[data-nav=brief]").click()
    expect(loc(".risk-feed a")).to_have_count(1)
    assert loc("#main").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
    assert not problems, problems
    print("PASS mobile briefing, zero purchases, no page errors", flush=True)


if __name__ == "__main__":
    exe = Path(sys.argv[1]).resolve()
    proof = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    with tempfile.TemporaryDirectory() as d:
        env = dict(HOME=d, PATH=os.getenv("PATH", ""), CWF_NO_QUOTES="1")
        fixture(Path(d), exe, env)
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
                exercise(
                    br.new_page(viewport={"width": 1366, "height": 768}), url, proof
                )
                br.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
