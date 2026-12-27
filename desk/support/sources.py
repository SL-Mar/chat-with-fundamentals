"""Fixed-destination adapters with a local credential file and no model-provided URLs."""

import datetime as dt
import email.utils
import html as html_lib
import json
import os
import re
import sqlite3
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UTC = dt.timezone.utc
LOCAL_MODEL = "qwen3:8b"


def clean(value, size=6000):
    # Never emit terminal control sequences from untrusted data.
    return re.sub(
        r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "", str(value)
    )[:size]


def one_line(value, size=300):
    return " ".join(clean(value, size * 2).split())[:size]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def fetch(url, timeout=10):
    req = urllib.request.Request(
        url, headers={"User-Agent": "SLMar Quant/1 local research"}
    )
    with client.open(req, timeout=timeout) as response:
        body = response.read(3000001)
    if len(body) > 3000000:
        raise ValueError("Source response too large")
    return body


def cached(conn, service, key, ttl, load):
    now = time.time()
    row = conn.execute(
        "SELECT at,body FROM ot_sources WHERE service=? AND query=?", (service, key)
    ).fetchone()
    if row and 0 <= now - row[0] < ttl:
        return json.loads(row[1]), True
    value = load()
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO ot_sources VALUES(?,?,?,?)",
            (service, key, now, json.dumps(value)),
        )
        conn.execute(
            "INSERT INTO ot_source_usage(at,service,cost) VALUES(?,?,?)",
            (dt.datetime.now(UTC).isoformat(), service, value.get("cost")),
        )
    return value, False


def openalex(conn, topic):
    topic = one_line(topic, 240).strip()
    if not topic or re.search(
        r"(@|https?://|[$€]|api[_-]?key|password|token=)", topic, re.I
    ):
        raise ValueError("Use a public research topic without account details.")

    def load():
        pars = dict(
            search=topic,
            filter="is_retracted:false",
            per_page=5,
            select="id,title,doi,publication_year,authorships,primary_location,open_access,cited_by_count,abstract_inverted_index",
        )
        data = json.loads(
            fetch("https://api.openalex.org/works?" + urllib.parse.urlencode(pars))
        )
        results = []
        for r in data["results"]:
            work = r.get("id", "")
            if not re.fullmatch(r"https://openalex.org/W[0-9]+", work):
                continue
            doi = r.get("doi") or ""
            url = (
                doi
                if re.fullmatch(r"https://doi\.org/10\.[0-9]+/[^\s\x00-\x1f]+", doi)
                else work
            )
            authors = [
                one_line((x.get("author") or {}).get("display_name") or "", 60)
                for x in (r.get("authorships") or [])[:3]
            ]
            inv = r.get("abstract_inverted_index") or {}
            words = sorted(
                (p, word)
                for word, places in inv.items()
                for p in places
                if isinstance(p, int) and 0 <= p < 260
            )
            abstract = one_line(" ".join(w for _, w in words), 1450)
            venue = ((r.get("primary_location") or {}).get("source") or {}).get(
                "display_name"
            )
            results.append(
                dict(
                    title=one_line(r.get("title") or "Untitled", 250),
                    year=r.get("publication_year"),
                    author=", ".join(authors[:2])
                    + (" et al." if len(authors) > 2 else ""),
                    venue=one_line(venue or "", 100),
                    abstract=abstract,
                    url=url,
                    openalex=work,
                    oa=bool((r.get("open_access") or {}).get("is_oa")),
                    cited=r.get("cited_by_count", 0),
                )
            )
        return {
            "topic": topic,
            "papers": results,
            "cost": data.get("meta", {}).get("cost_usd"),
            "retrieved": dt.datetime.now(UTC).isoformat(),
        }

    return cached(conn, "OpenAlex", topic, 86400, load)


def qwen(messages, stream=False, schema=None):
    if os.environ.get("SLMAR_QUANT_NO_AI") == "1":
        raise ConnectionError("Offline mode")
    request = {
        "model": LOCAL_MODEL,
        "messages": messages,
        "stream": stream,
        "think": False,
        "options": {
            "temperature": 0.1,
            "num_ctx": 6144,
            "num_predict": 250 if schema else 550,
        },
    }
    if schema:
        request["format"] = schema
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        json.dumps(request).encode(),
        {"Content-Type": "application/json"},
    )
    with client.open(req, timeout=50) as result:
        for line in result:
            if len(line) > 200000:
                raise ValueError("Model response too large")
            part = json.loads(line)
            if part.get("error"):
                raise ConnectionError("Local model unavailable")
            yield clean(part.get("message", {}).get("content", "")), part
            if part.get("done"):
                break


class EODClient:
    """Small Streamable HTTP client. Fixed EODHD origin and read-only tool choices."""

    def __init__(self, key):
        self.url = "https://mcp.eodhd.com/v1/mcp?" + urllib.parse.urlencode(
            {"apikey": key}
        )
        self.header = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "SLMar Quant/1",
        }
        self.serial = 0
        version = "2025-06-18"
        data = self.rpc(
            "initialize",
            {
                "protocolVersion": version,
                "capabilities": {},
                "clientInfo": {"name": "slmar-quant", "version": "1"},
            },
        )
        self.header["MCP-Protocol-Version"] = data.get("protocolVersion", version)
        self.rpc("notifications/initialized", {}, True)
        self.tools = {t["name"]: t for t in self.rpc("tools/list", {}).get("tools", [])}

    def rpc(self, method, params, notify=False):
        self.serial += 1
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            msg["id"] = self.serial
        request = urllib.request.Request(
            self.url, json.dumps(msg).encode(), self.header
        )
        with client.open(request, timeout=12) as res:
            if res.headers.get("Mcp-Session-Id"):
                self.header["Mcp-Session-Id"] = res.headers["Mcp-Session-Id"]
            if notify:
                return {}
            if "event-stream" in res.headers.get("Content-Type", ""):
                count = 0
                for line in res:
                    count += len(line)
                    if count > 9000000:
                        raise ValueError("MCP reply too long")
                    if line.startswith(b"data:"):
                        answer = json.loads(line[5:])
                        if answer.get("id") == self.serial:
                            break
                else:
                    raise ValueError("Missing MCP response")
            else:
                answer = json.loads(res.read(9000000))
        if answer.get("id") != self.serial or "result" not in answer:
            raise ValueError("EODHD request declined")
        return answer["result"]

    def call(self, name, args):
        if (
            name
            not in (
                "get_company_news",
                "get_sentiment_data",
                "get_intraday_historical_data",
                "get_fundamentals_data",
            )
            or name not in self.tools
        ):
            raise ValueError("Unavailable EODHD tool")
        props = self.tools[name]["inputSchema"]["properties"]
        if not set(args).issubset(props) or any(
            "token" in k or "key" in k for k in args
        ):
            raise ValueError("Unexpected EODHD arguments")
        result = self.rpc("tools/call", {"name": name, "arguments": args})
        if result.get("isError"):
            raise ValueError("EODHD tool error")
        payload = (result.get("structuredContent") or {}).get("result")
        if payload is None:
            payload = result["content"][0]["text"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        if isinstance(payload, dict) and "error" in payload:
            raise ValueError("EODHD data unavailable")
        return payload


def credential():
    if os.getenv("CWF_LOCAL") and os.getenv("CWF_KEY_PATH"):
        from pathlib import Path

        key = Path(os.environ["CWF_KEY_PATH"])
        try:
            if (
                key.is_file()
                and not key.is_symlink()
                and not key.stat().st_mode & 0o077
                and key.stat().st_size <= 162
            ):
                saved = key.read_text().strip()
                if re.fullmatch(r"[a-zA-Z0-9._-]{8,160}", saved):
                    return saved
        except (OSError, UnicodeError):
            pass
    return (
        os.environ.get("SLMAR_QUANT_EODHD_KEY") or os.environ.get("EODHD_API_KEY") or ""
    ).strip()


class Data:
    def __init__(self, conn, demo):
        self.conn = conn
        self.demo = demo
        self.client = None
        self.calls = 0

    def allowed(self, sym):
        if self.demo:
            raise ValueError("Simulation has no live news or intraday feed.")
        if not credential() and sym != "AAPL.US":
            raise ValueError(
                "This listing needs your EODHD key. Type connect to enter it for this chat."
            )

    def call(self, name, args):
        if os.getenv("CWF_LOCAL"):
            raise ValueError(
                "Use the matching View block to review the quota and update EODHD."
            )
        if not self.client:
            self.client = EODClient(credential() or "demo")
        self.calls += 1
        return self.client.call(name, args)

    def intraday(self, symbol, minutes):
        from zoneinfo import ZoneInfo

        self.allowed(symbol)
        size = 5 if minutes % 5 == 0 else 1

        def load():
            now = int(time.time())
            rows = self.call(
                "get_intraday_historical_data",
                dict(
                    ticker=symbol,
                    interval=str(size) + "m",
                    from_timestamp=now - (32 if size == 5 else 9) * 86400,
                    to_timestamp=now,
                ),
            )
            if not isinstance(rows, list) or not rows:
                raise ValueError("No intraday bars for this listing.")
            bars = {}
            us = symbol.endswith(".US")
            tz = ZoneInfo("America/New_York" if us else "Europe/Paris")
            start = 570 if us else 540
            end = 960 if us else 1050
            for b in rows:
                try:
                    t = dt.datetime.fromtimestamp(int(b["timestamp"]), tz)
                    if t.weekday() > 4 or not start <= t.hour * 60 + t.minute < end:
                        continue
                    o, h, l, c, v = [
                        float(b[k]) for k in ("open", "high", "low", "close", "volume")
                    ]
                    if not (
                        0 < l <= min(o, c) <= max(o, c) <= h < 1e10 and 0 <= v < 1e16
                    ):
                        continue
                    date = t.strftime("%Y-%m-%d %H:%M")
                    bars[date] = dict(
                        date=date, open=o, high=h, low=l, close=c, volume=v
                    )
                except (KeyError, ValueError, TypeError, OverflowError):
                    continue
            if not bars:
                raise ValueError("No valid regular-session bars were returned.")
            return {
                "bars": [bars[d] for d in sorted(bars)],
                "start": start,
                "zone": str(tz),
                "size": size,
            }

        return cached(self.conn, "EODHD intraday", symbol + str(size), 300, load)[0]

    def feed(self, symbol=""):
        self.allowed(symbol)

        def load():
            if symbol:
                rows = self.call("get_company_news", {"ticker": symbol, "limit": 20})
            else:
                if os.getenv("CWF_LOCAL"):
                    raise ValueError("Use the News block for EODHD requests.")
                # The MCP news tool requires a ticker or tag. Use EODHD's general feed here.
                pars = urllib.parse.urlencode(
                    dict(api_token=credential(), fmt="json", limit=40)
                )
                self.calls += 1
                rows = json.loads(fetch("https://eodhd.com/api/news?" + pars))
            if not isinstance(rows, list):
                raise ValueError("News unavailable.")
            items = []
            known = set()
            scores = []
            now = dt.datetime.now(UTC)
            for x in rows:
                try:
                    stamp = dt.datetime.fromisoformat(x["date"].replace("Z", "+00:00"))
                    if stamp.tzinfo is None:
                        stamp = stamp.replace(tzinfo=UTC)
                    stamp = stamp.astimezone(UTC)
                    if not dt.timedelta(0) <= now - stamp <= dt.timedelta(days=7):
                        continue
                    title = one_line(html_lib.unescape(x["title"]), 200)
                    key = title.casefold()[:90]
                    if not title or key in known:
                        continue
                    known.add(key)
                    url = x.get("link") or ""
                    parsed = urllib.parse.urlsplit(url)
                    if (
                        parsed.scheme != "https"
                        or not parsed.hostname
                        or parsed.username
                        or len(url) > 1800
                        or clean(url) != url
                        or "api_token=" in url
                    ):
                        url = ""
                    val = (x.get("sentiment") or {}).get("polarity")
                    if isinstance(val, (float, int)) and -1 <= val <= 1:
                        scores.append(val)
                    items.append(
                        {
                            "title": title,
                            "date": stamp.strftime("%Y-%m-%d %H:%M"),
                            "url": url,
                        }
                    )
                except (TypeError, AttributeError, KeyError, ValueError):
                    continue
            items.sort(key=lambda i: i["date"], reverse=True)
            return {
                "symbol": symbol or "Market",
                "news": items[:20] if symbol else items[:4],
                "polarity": sum(scores) / len(scores) if scores else None,
                "n": len(scores),
                "retrieved": now.isoformat(),
            }

        result, hit = cached(
            self.conn, "EODHD headlines", symbol or "general", 300, load
        )
        result["cached"] = hit
        return result

    def sentiment(self, symbol):
        self.allowed(symbol)

        def load():
            now = dt.datetime.now(UTC).date()
            d = self.call(
                "get_sentiment_data",
                dict(
                    symbols=symbol,
                    start_date=str(now - dt.timedelta(days=6)),
                    end_date=str(now),
                ),
            )
            rows = d.get(symbol, [])
            valid = [
                r
                for r in rows
                if isinstance(r.get("normalized"), (int, float))
                and -1 <= r["normalized"] <= 1
                and int(r.get("count", 0)) > 0
            ]
            if not valid:
                raise ValueError("No sentiment sample")
            recent = max(valid, key=lambda r: r["date"])
            return dict(
                date=recent["date"],
                value=recent["normalized"],
                count=int(recent["count"]),
            )

        return cached(self.conn, "EODHD sentiment", symbol, 900, load)[0]

    def fundamental(self, symbol):
        self.allowed(symbol)

        def load():
            raw = self.call(
                "get_fundamentals_data",
                dict(
                    ticker=symbol,
                    sections=["General", "Highlights", "Valuation"],
                    include_financials=False,
                ),
            )
            h = raw.get("Highlights") or {}
            v = raw.get("Valuation") or {}
            g = raw.get("General") or {}
            keys = {
                "pe": "PERatio",
                "roe": "ReturnOnEquityTTM",
                "revenue_growth": "QuarterlyRevenueGrowthYOY",
                "earnings_growth": "QuarterlyEarningsGrowthYOY",
                "operating_margin": "OperatingMarginTTM",
                "profit_margin": "ProfitMargin",
                "pe_forward": "ForwardPE",
                "ev_ebitda": "EnterpriseValueEbitda",
            }
            numbers = {}
            for k, field in keys.items():
                x = h.get(field, v.get(field))
                if isinstance(x, (float, int)):
                    numbers[k] = x
            if not numbers:
                raise ValueError("No current fundamentals")
            return {
                "metrics": numbers,
                "asof": one_line(g.get("UpdatedAt") or "", 20),
                "retrieved": dt.datetime.now(UTC).isoformat(),
            }

        return cached(self.conn, "EODHD fundamentals", symbol, 21600, load)[0]


def granularity(text):
    text = re.sub(r"(\d+)M\b", r"\1mo", text)
    m = re.search(
        r"\b(\d{1,4})\s*[- ]?\s*(minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|w|months?|mos?|quarters?|q|years?|y)\b",
        text,
        re.I,
    )
    if m:
        n = int(m[1])
        u = m[2].lower()
        if n == 0:
            raise ValueError("Choose a positive candle interval.")
        unit = "mo" if u.startswith("mo") else u[0]
    else:
        n = 1
        unit = next(
            (
                v
                for k, v in [
                    ("monthly", "mo"),
                    ("quarterly", "q"),
                    ("yearly", "y"),
                    ("weekly", "w"),
                    ("hourly", "h"),
                    ("minute", "m"),
                ]
                if k in text.lower()
            ),
            "d",
        )
    if re.search(r"\b(?:\d+\s*(?:s|seconds?)|second[- ]candles?|ticks?)\b", text, re.I):
        raise ValueError("The finest supported candle is one minute.")
    return n, unit


def regroup(bars, n, u, start=0):
    """OHLCV aggregation. Anchor intraday buckets at the local session open."""
    groups = {}
    for i, b in enumerate(bars):
        stamp = dt.datetime.fromisoformat(b["date"])
        if u in ("m", "h"):
            minutes = n * (60 if u == "h" else 1)
            offset = (
                start + ((stamp.hour * 60 + stamp.minute - start) // minutes) * minutes
            )
            key = (stamp.date(), offset)
            label = f"{stamp:%Y-%m-%d} {offset // 60:02}:{offset % 60:02}"
        else:
            if u == "d":
                key = i // n
            elif u == "w":
                key = (stamp.toordinal() - 1) // (7 * n)
            elif u in ("mo", "q", "y"):
                key = (stamp.year * 12 + stamp.month - 1) // (
                    n * {"mo": 1, "q": 3, "y": 12}[u]
                )
            else:
                raise ValueError("Unknown candle interval")
            label = b["date"]
        if key not in groups:
            groups[key] = dict(b, date=label)
        else:
            g = groups[key]
            g["high"] = max(g["high"], b["high"])
            g["low"] = min(g["low"], b["low"])
            g["close"] = b["close"]
            g["volume"] += b["volume"]
    return list(groups.values())


def market_headlines(conn):
    # Fixed broad query only. Never send user text or positions to this fallback.
    def load():
        pars = urllib.parse.urlencode(
            dict(
                q="stock market stocks markets when:3d",
                hl="en-US",
                gl="US",
                ceid="US:en",
            )
        )
        raw = fetch("https://news.google.com/rss/search?" + pars, timeout=8)
        if b"<!ENTITY" in raw.upper() or b"<!DOCTYPE" in raw.upper():
            raise ValueError("Invalid news feed")
        now = dt.datetime.now(UTC)
        items = []
        known = set()
        for x in ET.fromstring(raw).findall("./channel/item"):
            try:
                at = email.utils.parsedate_to_datetime(
                    x.findtext("pubDate", "")
                ).astimezone(UTC)
                if not dt.timedelta() <= now - at <= dt.timedelta(days=3):
                    continue
            except (TypeError, ValueError, AttributeError):
                continue
            url = x.findtext("link", "")
            title = one_line(html_lib.unescape(x.findtext("title", "")), 220)
            if (
                not title
                or title[:70] in known
                or not re.fullmatch(
                    r"https://news\.google\.com/rss/articles/[A-Za-z0-9_?=.%&-]+", url
                )
            ):
                continue
            known.add(title[:70])
            items.append(
                {"title": title, "date": at.strftime("%Y-%m-%d %H:%M"), "url": url}
            )
        items.sort(key=lambda i: i["date"], reverse=True)
        if not items:
            raise ValueError("No current market articles")
        return {
            "source": "Google News fallback",
            "symbol": "Market",
            "news": items[:4],
            "retrieved": now.isoformat(),
        }

    data, hit = cached(conn, "Google News market", "general", 300, load)
    data["cached"] = hit
    return data
