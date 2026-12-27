"""Opt-in market context. One EOD request per symbol per UTC day and local state."""

from datetime import date, timedelta
from pathlib import Path
from statistics import mean, median
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
from urllib.error import HTTPError
import json, math, os, re, gzip

GROUPS = {
    "Product tankers": ["STNG", "TRMD", "ASC"],
    "Crude tankers": ["FRO", "DHT", "TNK"],
    "Dry bulk": ["SBLK", "GNK", "DSX"],
    "Containers": ["ZIM", "MATX"],
    "LNG shipping": ["FLNG"],
    "Refiners": ["VLO", "MPC", "PSX"],
    "Oil majors": ["XOM", "CVX", "SHEL"],
    "Commodity funds": ["USO", "BNO", "UNG", "DBA"],
    "Benchmark": ["VTI"],
}
GROUP = {ticker + ".US": g for g, items in GROUPS.items() for ticker in items}
START = [
    "VTI.US",
    "STNG.US",
    "TRMD.US",
    "ASC.US",
    "FRO.US",
    "VLO.US",
    "MPC.US",
    "USO.US",
]
EXTENDED = START + [k for k in GROUP if k not in START]
API = "https://eodhd.com/api/eod/"


class LocalOnlyRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def plan(mode, symbols, years, limit, futures=None):
    if mode == "public":
        if symbols or futures or years:
            raise ValueError("Choose starter or research for market data.")
        return dict(mode=mode, symbols=[], years=0, limit=0, futures=[])
    if mode not in ("starter", "research"):
        raise ValueError("Invalid market mode")
    names = list(
        dict.fromkeys(
            ["VTI.US"] + (symbols or (START if mode == "starter" else EXTENDED))
        )
    )
    if any(n not in GROUP for n in names):
        raise ValueError("Select symbols from the universe.")
    years = years if years is not None else (1 if mode == "starter" else 5)
    if not 1 <= years <= (1 if mode == "starter" else 10):
        raise ValueError("Choose an available history window.")
    pair = futures or []
    if pair:
        if mode != "research" or len(pair) != 2:
            raise ValueError("A WTI pair requires research mode.")

        def maturity(n):
            m = re.fullmatch(r"CL([FGHJKMNQUVXZ])(\d{2})-NYM\.COMM", n)
            if not m:
                raise ValueError("Expected two dated NYMEX crude symbols.")
            return int(m[2]), "FGHJKMNQUVXZ".index(m[1])

        if maturity(pair[0]) >= maturity(pair[1]):
            raise ValueError("Use distinct maturities, nearest first.")
    if not len(names) + len(pair) <= limit <= 40 or (mode == "starter" and limit > 20):
        raise ValueError(
            "Reduce symbols or set an explicit daily request cap within this preset."
        )
    return dict(mode=mode, symbols=names, years=years, limit=limit, futures=pair)


def request(symbol, token, start, end):
    # The token exists only at the request boundary. No redirects, proxies, URL logs or exceptions with URLs.
    try:
        query = urlencode(
            dict(
                api_token=token,
                fmt="json",
                period="d",
                order="a",
                **{"from": start, "to": end},
            )
        )
        r = Request(
            API + symbol + "?" + query, headers={"User-Agent": "SLMar-Quant/0.1"}
        )
        with build_opener(ProxyHandler({}), LocalOnlyRedirect()).open(
            r, timeout=18
        ) as response:
            raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            return None, "Response too large"
        data = json.loads(raw)
        if not isinstance(data, list):
            return None, "Unavailable response"
        return data, ""
    except HTTPError as e:
        return None, "HTTP " + str(e.code)
    except Exception:
        return None, "Unavailable response"


def clean(rows, symbol, start, end):
    prices = {}
    for row in rows:
        try:
            d = date.fromisoformat(row["date"])
            v = float(row["close" if symbol.endswith(".COMM") else "adjusted_close"])
            if not (math.isfinite(v) and start <= d <= end):
                continue
            if not symbol.endswith(".COMM") and v <= 0:
                continue
            if d.isoformat() in prices:
                raise RuntimeError("Duplicate provider day")
            prices[d.isoformat()] = v
        except (ValueError, TypeError, KeyError):
            continue
    return dict(sorted(prices.items()))


def collect(cfg, root, now, fetch=request):
    if not cfg["symbols"]:
        return dict(config=cfg, rows=[], errors=[], calls=0, groups=GROUPS)
    token = os.environ.get("EODHD_API_TOKEN", "").strip()
    if not token:
        return dict(
            config=cfg,
            rows=[],
            errors=["No local key. Public data only."],
            calls=0,
            groups=GROUPS,
        )
    day = now.date()
    folder = Path(root) / "markets"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = folder / "cache.gz"
    cache = json.loads(gzip.decompress(file.read_bytes())) if file.exists() else {}
    if cache.get("date") != day.isoformat():
        cache = dict(date=day.isoformat(), prices={}, errors={}, calls=0)

    def save():
        tmp = file.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(json.dumps(cache).encode()))
        os.replace(tmp, file)

    # Exclude today even when an exchange publishes an interim bar.
    end = day - timedelta(days=1)
    start = day - timedelta(days=365 * cfg["years"])
    for n in cfg["symbols"] + cfg["futures"]:
        if any(
            v in ("HTTP 401", "HTTP 402", "HTTP 403", "HTTP 429")
            for v in cache["errors"].values()
        ):
            if n not in cache["prices"]:
                cache["errors"].setdefault(n, "Requests paused after provider refusal")
            continue
        if n in cache["prices"] or n in cache["errors"]:
            continue
        if cache["calls"] >= cfg["limit"]:
            break
        cache["calls"] += 1
        cache["errors"][n] = "Request interrupted"
        save()
        try:
            rows, err = fetch(n, token, start.isoformat(), end.isoformat())
            if err:
                cache["errors"][n] = (
                    err if re.fullmatch(r"HTTP \d{3}", err) else "Unavailable response"
                )
            else:
                prices = clean(rows, n, start, end)
                if prices:
                    cache["prices"][n] = prices
                    del cache["errors"][n]
                else:
                    cache["errors"][n] = "No valid observations"
        except Exception:
            cache["errors"][n] = "Invalid series"
        save()

    return compare(cfg, cache["prices"], day, cache["calls"], cache["errors"])


def compare(cfg, prices, day, calls=0, errors=None):
    """Match both security and benchmark dates. Non-overlapping windows start at the earliest matched close."""
    problems = dict(errors or {})
    benchmark = prices.get("VTI.US", {})
    output = []
    for n in cfg["symbols"]:
        values = prices.get(n, {})
        days = sorted(values.keys() & benchmark.keys())
        if len(days) < 6:
            problems.setdefault(n, "Fewer than six shared closes with VTI")
            continue
        if (day - date.fromisoformat(days[-1])).days > 7:
            problems[n] = "Last matched price older than seven days"
            continue

        def ret(series, a, b):
            return 100 * (series[b] / series[a] - 1)

        def excess(a, b):
            return ret(values, a, b) - ret(benchmark, a, b)

        diff = excess(days[-6], days[-1])
        segments = [
            excess(days[i - 5], days[i])
            if (date.fromisoformat(days[i]) - date.fromisoformat(days[i - 5])).days
            <= 12
            else None
            for i in range(5, len(days) - 5, 5)
        ]
        windows = [x for x in segments if x is not None]
        if (date.fromisoformat(days[-1]) - date.fromisoformat(days[-6])).days > 12:
            problems[n] = "Gap in latest matched interval"
            continue
        # The next five-session window is disjoint from the signal window. Count each pair once.
        paired = [
            (x, y)
            for x, y in zip(segments[::2], segments[1::2])
            if x is not None and y is not None
        ]
        after = [y for x, y in paired if x >= 2]
        output.append(
            dict(
                sample=len(after),
                following=round(median(after), 2) if len(after) >= 5 else None,
                reference=round(median(y for x, y in paired), 2)
                if len(after) >= 5
                else None,
                symbol=n,
                group=GROUP[n],
                start=days[0],
                end=days[-1],
                base=days[-6],
                count=len(days),
                change=round(ret(values, days[-6], days[-1]), 2),
                excess=round(diff, 2),
                windows=len(windows),
                rank=round(100 * mean(x <= diff for x in windows))
                if len(windows) >= 20 and n != "VTI.US"
                else None,
            )
        )
    curve = None
    if cfg["futures"]:
        near, far = cfg["futures"]
        both = prices.get(near, {}).keys() & prices.get(far, {}).keys()
        if both and (day - date.fromisoformat(max(both))).days <= 7:
            d = max(both)
            curve = dict(
                day=d,
                near=near,
                far=far,
                spread=round(prices[near][d] - prices[far][d], 3),
            )
        else:
            problems["WTI pair"] = "No recent common dated close"
    return dict(
        config=cfg,
        groups=GROUPS,
        rows=output,
        calls=calls,
        errors=[n + " · " + msg for n, msg in problems.items()],
        curve=curve,
    )


def readout(market):
    groups = {}
    for r in market["rows"]:
        if r["group"] in ("Product tankers", "Refiners"):
            groups.setdefault((r["base"], r["end"], r["group"]), []).append(r["excess"])
    notes = []
    for (a, b, g), xs in sorted(groups.items()):
        if len(xs) > 1:
            notes.append(
                f"{g} · median excess vs VTI {median(xs):+.2f} pp across {len(xs)} shares, {a} to {b}."
            )
    c = market.get("curve")
    if c:
        notes.append(
            f"WTI near less far close {c['spread']:+.3f} USD/bbl on {c['day']}."
        )
    return notes
