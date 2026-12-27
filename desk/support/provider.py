"""Small, fixed-destination transports. No URLs, shell commands or tools from the model."""

import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def send(url, body=None, headers=None):
    data = json.dumps(body).encode() if body else None
    h = {"Content-Type": "application/json", "User-Agent": "SLMar Quant/1"}
    h.update(headers or {})
    req = urllib.request.Request(url, data, h)
    with client.open(req, timeout=90 if body else 12) as res:
        return json.loads(res.read(2_000_000))


def main():
    job = json.load(sys.stdin)
    if job["provider"] == "events":

        def load(path, **kw):
            kw.update(api_token=os.environ["SLMAR_QUANT_EODHD_KEY"], fmt="json")
            return send(
                "https://eodhd.com/api/" + path + "?" + urllib.parse.urlencode(kw)
            )

        now = dt.datetime.now(dt.timezone.utc).date()
        cal = load(
            "calendar/earnings",
            symbols=job["symbol"],
            **{"from": str(now), "to": str(now + dt.timedelta(days=90))},
        )
        news = load("news", s=job["symbol"], limit=5)
        dates = [
            str(x["report_date"])
            for x in cal["earnings"]
            if x.get("code") == job["symbol"]
            and x.get("report_date")
            and str(x["report_date"]) >= str(now)
        ]
        return {
            "earnings": min(dates, default=None),
            "news": [
                {"title": str(n["title"])[:300], "date": str(n["date"])[:10]}
                for n in news[:5]
            ],
        }
    request = {"model": job["model"], "messages": job["messages"], "stream": False}
    if job["provider"] == "local":
        request.update(
            think=False,
            options={"temperature": 0.1, "num_predict": 700, "num_ctx": 4096},
        )
        res = send("http://127.0.0.1:11434/api/chat", request)
        return {
            "answer": res["message"]["content"],
            "input": res.get("prompt_eval_count"),
            "output": res.get("eval_count"),
        }
    if job["provider"] == "router":
        request.update(
            max_tokens=700,
            temperature=0.1,
            provider={
                "only": ["anthropic"],
                "allow_fallbacks": False,
                "max_price": {"prompt": 2, "completion": 10, "request": 0},
            },
        )
        if job["model"] in ("deepseek/deepseek-v4-flash", "deepseek/deepseek-v4-pro"):
            pro = job["model"].endswith("-pro")
            request.update(
                max_tokens=2200 if pro else 700,
                reasoning={"effort": "high" if pro else "none", "exclude": True},
                provider={
                    "allow_fallbacks": False,
                    "data_collection": "deny",
                    "max_price": {
                        "prompt": 1.5 if pro else 0.3,
                        "completion": 4 if pro else 0.6,
                        "request": 0,
                    },
                },
            )
        return send(
            "https://openrouter.ai/api/v1/chat/completions",
            request,
            {"Authorization": "Bearer " + os.environ["SLMAR_QUANT_OPENROUTER_KEY"]},
        )
    raise ValueError()


try:
    print(json.dumps(main()))
except Exception:
    sys.exit(1)
