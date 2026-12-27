"""Exercise standalone HTML, replay and the paid-review boundary. No provider traffic."""

import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from unittest.mock import patch

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
exe = root.parent / "target/release/chat-with-fundamentals"
space = dict(__name__="terminal_test")
for module in ("sources", "display", "candles", "terminal"):
    path = root / "support" / (module + ".py")
    exec(compile(path.read_text(), str(path), "exec"), space)

env = {
    k: v
    for k, v in os.environ.items()
    if not k.startswith(("SLMAR_QUANT_", "EODHD_", "FORCE_COLOR"))
}
guarded = dict(compare=True)
space["accept_commentary"](guarded, "A has a higher price (111.75 vs 150.24).")
assert "answer" not in guarded and guarded["commentary_omitted"]
good = dict(compare=True)
space["accept_commentary"](good, "Verify earnings dates for both companies [1] [2].")
assert good["answer"].startswith("Verify")
space["accept_commentary"](good, "Check for low liquidity ahead of the event [1].")
assert not good.get("commentary_omitted")
summary = space["comparison_summary"](
    [
        dict(symbol="A", price=111.75, atr=1.89, month=2.51),
        dict(symbol="B", price=150.24, atr=1.88, month=3.45),
    ]
)
assert summary == [
    ("Highest 21D return", "B  +3.5%"),
    ("Lowest ATR / price", "B  1.3%"),
], summary
env.update(NO_COLOR="1", SLMAR_QUANT_NO_AI="1", COLUMNS="80")


def cli(*args, text="", width=80):
    return subprocess.check_output(
        [exe, "--demo", *args],
        env=dict(env, COLUMNS=str(width)),
        input=text,
        text=True,
        timeout=25,
    )


def eventually(page, condition):
    # The offline chart deliberately disallows the eval used by wait_for_function.
    for _ in range(50):
        if page.evaluate(condition):
            return
        page.wait_for_timeout(40)
    raise AssertionError(condition)


def rendered(artifact, chart):
    requests, errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        for width in (1140, 375):
            page = browser.new_page(
                viewport={"width": width, "height": 750}, offline=True
            )
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("request", lambda r: requests.append(r.url))
            page.goto(artifact.as_uri())
            page.wait_for_selector("#plot canvas", timeout=3500)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.locator("#date").inner_text() == chart["bars"][-1]["date"]
            assert page.evaluate("LightweightCharts.version()") == "5.4.0"
            assert page.evaluate("candles.data().length") == len(chart["bars"])
            assert (
                page.locator('[href="https://eodhd.com/pricing?via=slmar"]').count()
                == 1
            )
            if len(chart["bars"]) > 90:
                btn = page.locator("[data-ma='20']")
                btn.click()
                assert btn.get_attribute("aria-pressed") == "false"
                page.locator("[data-range='30']").click()
                eventually(
                    page,
                    "chart.timeScale().getVisibleLogicalRange().from>bars.length-34",
                )
                box = page.locator("#plot").bounding_box()
                page.mouse.move(box["x"] + 85, box["y"] + 95)
                eventually(
                    page, "document.getElementById('date').textContent!==last.date"
                )
                page.locator("[data-range='0']").click()
                eventually(page, "chart.timeScale().getVisibleLogicalRange().from<1")
            else:
                assert page.locator("[data-ma='20']").is_disabled()
                assert (
                    page.evaluate(
                        "new Date(points[0].time*1000).toISOString().slice(11,16)"
                    )
                    == "09:30"
                )
            page.close()
        browser.close()
    assert not errors, errors
    assert set(requests) == {artifact.as_uri()}, requests


with tempfile.TemporaryDirectory() as h:
    env["SLMAR_QUANT_HOME"] = h
    for w in (38, 58, 80, 114):
        result = cli(
            text="new\nFind three longs for five days\nchart the second one\nquit\n",
            width=w,
        )
        assert "SLMar Quant" in result and "via=slmar" in result and "Target" in result
        assert all(len(line) <= w for line in result.splitlines()), w
    cli(
        text="new\nFind three longs for five days\nTrading View chart for the second one\nweekly instead\nquit\n"
    )
    db_path = Path(h) / "demo" / "desk.sqlite"
    db = sqlite3.connect(db_path)
    rows = [
        (i, json.loads(b))
        for i, b in db.execute(
            "select id,body from ot_messages order by id desc limit 3"
        )
    ]
    n = rows[1][0]
    daily = rows[1][1]["charts"][0]
    weekly = rows[0][1]["charts"][0]
    assert daily["quote"]["symbol"] == rows[2][1]["quotes"][1]["symbol"]
    assert daily["interval"] == "1d" and weekly["interval"] == "1w"
    assert weekly["file"] != daily["file"]
    assert len(daily["bars"]) > 120 and len(weekly["bars"]) < len(daily["bars"])
    path = Path(daily["file"])
    assert (
        path.parent == db_path.parent / "charts"
        and path.stat().st_mode & 0o777 == 0o600
    )
    before = path.read_bytes()
    path.rename(path.with_suffix(".backup"))
    assert "Snapshot" in cli("chat", "show", str(n))
    assert path.read_bytes() == before
    assert db.execute(
        "SELECT COUNT(*) FROM ot_messages WHERE id>?", [rows[0][0]]
    ).fetchone() == (0,)
    assert "TradingView" in cli("tv", "SWING-DEMO.US", "1M")
    assert "1mo" in cli("chat", "tv")
    assert "TradingView" in cli("tradingview", "SWING-DEMO.US", "1d")
    rendered(path, daily)
    print(
        "PASS  Chart export and replay, three command forms, narrow tables, zoom, SMA, crosshair and offline rendering"
    )

    with patch.dict(os.environ, env, clear=True):
        c = space["Conversation"](exe, db_path, "other", True)
        sample = dict(
            quote=dict(
                symbol="XYZ.US",
                ccy="USD",
                adjusted=False,
                status="test </script><script>window.injected=true</script>",
                private="do-not-export",
            ),
            interval="15m",
            zone="America/New_York",
            bars=[
                dict(
                    date="2026-02-02 09:30",
                    open=10,
                    close=11,
                    low=9,
                    high=12,
                    volume=100,
                )
            ],
        )
        c.export_chart(sample)
        intraday = Path(sample["file"])
        assert (
            "do-not-export" not in intraday.read_text()
            and "</script><script>window.injected" not in intraday.read_text()
        )
    rendered(intraday, sample)
    print(
        "PASS  Short intraday series, exchange clock, field allowlist and script escaping"
    )

    with patch.dict(
        os.environ,
        dict(
            SLMAR_QUANT_OPENROUTER_KEY="fixture",
            SLMAR_QUANT_DAILY_USD=".20",
            SLMAR_QUANT_MONTHLY_USD="2",
            SLMAR_QUANT_DEEPSEEK="1",
        ),
        clear=True,
    ):
        assert not c.router_ready() and not c.deepseek
        c.demo = False
        assert c.router_ready()
        c.deepseek = True
        quotes = [
            dict(symbol="TEST.US", equity=1234567, notes="hidden", price=100),
            dict(symbol="OTHER.US", price=5),
        ]
        a = dict(kind="comparison", compare=True, quotes=quotes)
        packet = c.review_evidence(a)
        assert (
            list(packet) == ["comparison"]
            and "1234567" not in repr(packet)
            and "hidden" not in repr(packet)
        )
        assert not c.review_evidence(dict(a, drafts={"private": True}))
        assert not c.review_evidence(dict(kind="candles", charts=[sample]))
        assert not c.review_evidence(dict(kind="sources", papers=[{"title": "Book"}]))
        assert not c.review_evidence(dict(kind="book", book={"trades": []}))
        c.local_route = True
        assert not c.review_evidence(a)
        c.local_route = False
        assert c.review_evidence(dict(kind="papers", papers=[{"title": "Book"}]))
        assert not c.review_evidence(
            dict(kind="pulse", news=[dict(symbol="X", news=[])])
        )
        fake = dict(
            answer="Review",
            model=dict(
                id="deepseek/deepseek-v4-pro",
                receipt=22,
                task="comparison",
                usd="0.000125",
            ),
        )
        with patch(
            "subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, json.dumps(fake), ""),
        ) as run, contextlib.redirect_stdout(io.StringIO()):
            c.discuss("hidden message", a)
            assert (
                run.call_count == 1 and run.call_args.args[0][-1] == "terminal-review"
            )
            payload = json.loads(run.call_args.kwargs["input"])
            assert payload == dict(confirm=True, evidence=packet)
            assert "hidden" not in repr(payload)
            assert "$0.000125" in space["model_cost"](a)
        os.environ["SLMAR_QUANT_NO_AI"] = "1"
        assert not c.router_ready()
        with patch("subprocess.run", side_effect=AssertionError("unexpected provider")):
            c.discuss("compare", a)
    with patch.dict(os.environ, {}, clear=True), patch(
        "sys.stdin.isatty", return_value=True
    ), patch("builtins.input", side_effect=["0.20", "2"]), patch(
        "getpass.getpass", return_value="test-credential"
    ), patch.object(
        c, "costs", return_value="No charges"
    ), contextlib.redirect_stdout(
        io.StringIO()
    ) as capture:
        c.deepseek = False
        c.routing_info("deepseek on")
        assert c.deepseek and c.router_ready()
        assert "test-credential" not in capture.getvalue() and not os.getenv(
            "SLMAR_QUANT_OPENROUTER_KEY"
        )
        c.routing_info("deepseek off")
        assert not c.deepseek and not c.router_ready() and not c.router_config
    print(
        "PASS  Tool-specific reviews, sensitive fields excluded, disabled modes and receipt display"
    )
