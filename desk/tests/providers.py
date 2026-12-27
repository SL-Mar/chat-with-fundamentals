"""Verify transport contracts with in-memory responses and block every real connection."""

import io
import contextlib
import json
import runpy
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse, parse_qs

transport = Path(__file__).resolve().parents[1] / "support/provider.py"


def run(job, replies):
    calls = []

    class Mock:
        def open(self, req, timeout):
            calls.append(req)
            return io.BytesIO(json.dumps(replies.pop(0)).encode())

    with patch("urllib.request.build_opener", return_value=Mock()), patch(
        "socket.socket.connect", side_effect=AssertionError("network disabled")
    ), patch("sys.stdin", io.StringIO(json.dumps(job))), patch.dict(
        "os.environ",
        {"SLMAR_QUANT_OPENROUTER_KEY": "dummy", "SLMAR_QUANT_EODHD_KEY": "dummy"},
        clear=True,
    ), contextlib.redirect_stdout(
        io.StringIO()
    ) as out:
        runpy.run_path(str(transport))
    assert not replies
    return json.loads(out.getvalue()), calls


job = dict(
    provider="router", model="test/model", messages=[dict(role="user", content="trial")]
)
v, calls = run(job, [dict(id="gen-fixture", usage=dict(cost=0.00121))])
assert len(calls) == 1 and v["usage"]["cost"] == 0.00121
r = calls[0]
assert (
    urlparse(r.full_url).hostname == "openrouter.ai"
    and r.get_header("Authorization") == "Bearer dummy"
)
params = json.loads(r.data)
assert params["max_tokens"] == 700 and params["provider"]["allow_fallbacks"] is False
assert params["provider"]["only"] == ["anthropic"]
assert params["provider"]["max_price"]["completion"] == 10

for tier, budget, price in (("flash", 700, 0.6), ("pro", 2200, 4)):
    model = "deepseek/deepseek-v4-" + tier
    response, calls = run(
        dict(job, model=model), [dict(id="gen-review", usage=dict(cost=0.000024))]
    )
    assert len(calls) == 1 and response["usage"]["cost"] == 0.000024
    params = json.loads(calls[0].data)
    assert params["model"] == model and params["max_tokens"] == budget
    assert params["reasoning"]["exclude"] and "tools" not in params
    assert (
        "only" not in params["provider"] and not params["provider"]["allow_fallbacks"]
    )
    assert params["provider"]["max_price"]["completion"] == price
    assert params["provider"]["data_collection"] == "deny"

v, calls = run(
    dict(job, provider="local"), [dict(message={"content": "synthetic"}, eval_count=7)]
)
assert v["answer"] == "synthetic" and v["output"] == 7
assert (
    calls[0].full_url == "http://127.0.0.1:11434/api/chat"
    and calls[0].get_header("Authorization") is None
)

v, calls = run(
    dict(provider="events", symbol="EXAMPLE.US"),
    [
        {
            "earnings": [
                {"code": "EXAMPLE.US", "report_date": "2099-12-24"},
                {"code": "ELSE.US", "report_date": "2099-01-03"},
            ]
        },
        [{"title": "test", "date": "2026-12-24T13:00:00Z"}],
    ],
)
assert len(calls) == 2 and all(
    urlparse(req.full_url).hostname == "eodhd.com" for req in calls
)
assert parse_qs(urlparse(calls[0].full_url).query)["symbols"] == ["EXAMPLE.US"]
assert v == {
    "earnings": "2099-12-24",
    "news": [{"date": "2026-12-24", "title": "test"}],
}
v, _ = run(dict(provider="events", symbol="EXAMPLE.US"), [{"earnings": []}, []])
assert v["earnings"] is None
print(
    "PASS  Local Qwen, OpenRouter request limits and EODHD responses exercised without network access"
)
