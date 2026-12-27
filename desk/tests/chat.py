"""Offline terminal integration tests using synthetic quotes and provider fixtures only."""

import datetime as dt
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
exe = root.parent / "target/release/chat-with-fundamentals"
space = dict(__name__="chat_test")
for module in ("sources", "display", "candles", "terminal"):
    path = root / "support" / (module + ".py")
    exec(compile(path.read_text(), str(path), "exec"), space)
group = space["regroup"]
parse = space["granularity"]
assert parse("chart the second one") == (1, "d")
assert parse("1M candles") == (1, "mo")
assert parse("5m bars") == (5, "m")
assert parse("monthly") == (1, "mo")
assert parse("2-hour candles") == (2, "h")
try:
    parse("30 seconds")
except ValueError:
    pass
else:
    raise AssertionError("unsupported seconds")
sample = [
    dict(
        date="2026-12-23 09:30", open=10.0, low=9.0, high=11.0, close=10.5, volume=200
    ),
    dict(
        date="2026-12-23 09:35", open=10.5, low=10.0, high=13.0, close=12.0, volume=500
    ),
    dict(
        date="2026-12-23 09:45", open=12.0, low=11.0, high=14.0, close=11.0, volume=400
    ),
    dict(
        date="2026-12-24 09:30", open=10.0, low=8.0, high=12.0, close=11.0, volume=100
    ),
]
joined = group(sample, 15, "m", 570)
assert len(joined) == 3
assert joined[0] == dict(
    date="2026-12-23 09:30", open=10.0, high=13.0, low=9.0, close=12.0, volume=700
)
assert len(group(sample, 1, "w")) == 1
assert group(sample, 1, "w")[0]["volume"] == 1200
print(
    "PASS  Candle aggregation, independent sessions, literal timeframe and ordinal parsing"
)
env = {
    k: v for k, v in os.environ.items() if not k.startswith(("SLMAR_QUANT_", "EODHD_"))
}
env.update(SLMAR_QUANT_NO_AI="1", NO_COLOR="1", COLUMNS="110")


def cli(*args, text=""):
    result = subprocess.run(
        [exe, "--demo", *args],
        env=env,
        input=text,
        text=True,
        capture_output=True,
        timeout=45,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


with tempfile.TemporaryDirectory() as h:
    env["SLMAR_QUANT_HOME"] = h
    result = cli(
        text="\n".join(
            [
                "new",
                "Find three long positions for five days",
                "Compare the first two",
                "Chart the second one",
                "weekly instead",
                "simulate 5 days",
                "size all three for €10000",
                "its fundamentals",
                "artifacts",
                "quit",
                "",
            ]
        )
    )
    assert "3 of 3" in result and "10,000 simulated paths" in result, result[:500]
    db = sqlite3.connect(Path(h) / "demo/desk.sqlite")
    records = [
        json.loads(r[0]) for r in db.execute("SELECT body FROM ot_messages ORDER BY id")
    ]
    assert len(records) == 7, [a["kind"] for a in records]
    syms = [q["symbol"] for q in records[0]["quotes"]]
    assert [q["symbol"] for q in records[1]["quotes"]] == syms[:2]
    assert records[2]["charts"][0]["quote"]["symbol"] == syms[1]
    assert records[3]["charts"][0]["interval"] == "1w"
    assert records[4]["simulations"][0]["symbol"] == syms[1]
    assert len(records[4]["simulations"]) == 1
    assert records[5]["drafts"]["prefs"]["equity"] == 10000
    assert records[5]["drafts"]["risk"] <= 200
    assert "funds" in records[6]
    assert not json.loads(cli("book"))["trades"]
    assert "Snapshot" in cli("chat", "show", "3")
    again = cli(text="chart the first one\nquit\n")
    assert syms[0] in again
    assert db.execute("SELECT count(*) FROM trades").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM ot_messages").fetchone()[0] == 8
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert not db.execute("SELECT 1 FROM ot_sources").fetchone()
    print(
        "PASS  Conversation, remembered shortlist, comparison, sizing, simulation, charts and saved answers"
    )
    c = space["Conversation"](exe, Path(h) / "demo/desk.sqlite", "other", True)
    try:
        c.memory("show 3")
    except space["RequestError"]:
        pass
    else:
        raise AssertionError("cross-session replay")
    data = space["Data"](db, False)
    now = dt.datetime.now(dt.timezone.utc)
    records = [
        dict(
            date=now.isoformat(),
            title="Example company update",
            sentiment={"polarity": 0.4},
            link="https://example.com/a",
        ),
        dict(
            date=now.isoformat(),
            title="Example company update",
            sentiment={"polarity": 0.4},
            link="https://example.com/b",
        ),
        dict(
            date=now.isoformat(),
            title="Another update",
            sentiment={"polarity": -0.8},
            link="javascript:invalid",
        ),
        dict(
            date=(now - dt.timedelta(days=30)).isoformat(),
            title="Outdated update",
            sentiment={"polarity": 1.0},
            link="https://example.com/c",
        ),
    ]
    with patch.dict(os.environ, {"SLMAR_QUANT_EODHD_KEY": "fake"}, clear=True), patch(
        "socket.socket.connect", side_effect=AssertionError("network disabled")
    ), patch.dict(space, {"fetch": lambda url: json.dumps(records).encode()}):
        data.call = lambda name, params: (
            records
            if name == "get_company_news"
            else {"AAPL.US": [{"date": "2026-12-12", "count": 3, "normalized": 0.2}]}
        )
        assert data.feed()["polarity"] == -0.2
        f = data.feed("AAPL.US")
        assert len(f["news"]) == 2 and f["news"][1]["url"] == ""
        assert data.feed("AAPL.US")["cached"]
        assert data.sentiment("AAPL.US")["value"] == 0.2
        assert "fake" not in repr(db.execute("SELECT * FROM ot_sources").fetchall())
        papers = dict(
            meta=dict(cost_usd=0.001),
            results=[
                dict(
                    id="https://openalex.org/W123",
                    title="Paper",
                    abstract_inverted_index={"risk": [1], "Market": [0]},
                )
            ],
        )
        space["fetch"] = lambda _: json.dumps(papers).encode()
        response, hit = space["openalex"](db, "stock momentum")
        assert not hit and response["papers"][0]["abstract"] == "Market risk"
        assert space["openalex"](db, "stock momentum")[1]
    print(
        "PASS  Session isolation, pulse scores, freshness, URL filtering, deduplication and OpenAlex caching"
    )
