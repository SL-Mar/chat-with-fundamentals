"""Independent equities, opening reviews, feedback and end-of-session scorecards."""

import datetime as dt
import json
import math
import os
import subprocess
import tempfile
import urllib.parse
from pathlib import Path
import re
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
PARIS = ZoneInfo("Europe/Paris")


def quant_tables(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS sq_opening(session TEXT,day TEXT,recorded TEXT,body TEXT,PRIMARY KEY(session,day))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS sq_feedback(id INTEGER PRIMARY KEY,session TEXT,ref TEXT,at TEXT,comment TEXT)"
    )


def synthetic_opening():
    inputs = [
        ("RIVE", 52.0, [0.4, 0.85, 0.67, 1.14, 1.38, 1.61], 2.55, 9, 24, 12),
        ("AUBE", 84.7, [0.3, 0.83, 1.37, 1.11, 1.5, 1.72], 2.10, 16, 2, -6),
        ("PORT", 26.3, [0.22, 0.42, 0.71, 0.64, 0.98, 1.21], 1.90, 13, 28, 8),
        ("ALPE", 110.0, [0.1, -0.2, 0.25, 0.3, 0.2, 0.6], 1.6, 12, 23, 7),
        ("VENT", 56.0, [0.12, 0.2, 0.1, 0.56, 0.63, 0.94], 1.0, 12, 21, 6),
        ("JOUR", 25.0, [0.25, -0.1, -0.6, -0.4, -0.23, -0.54], 2.2, 12, 18, 3),
    ]

    def series(start, changes):
        return [start] + [round(start * (1 + x / 100), 4) for x in changes]

    return dict(
        day="2026-12-15",
        benchmark=series(100, [0.14, 0.11, 0.08, 0.23, 0.33, 0.41]),
        rows=[
            dict(
                symbol=s + "-DEMO.PA",
                prices=series(p, changes),
                volume=round(r * 10000),
                usual_volume=10000,
                spread_bps=b,
                earnings_days=e,
                earnings_growth_pct=g,
            )
            for s, p, changes, r, b, e, g in inputs
        ],
    )


def valid_number(x):
    return type(x) in (int, float) and math.isfinite(x)


def path_stats(prices):
    if (
        not isinstance(prices, list)
        or len(prices) != 7
        or not all(valid_number(p) and p > 0 for p in prices)
    ):
        raise ValueError("Expected the opening price and six five-minute closes.")
    change = 100 * (prices[-1] / prices[0] - 1)
    volatility = 100 * math.sqrt(
        sum(math.log(b / a) ** 2 for a, b in zip(prices, prices[1:]))
    )
    return change, volatility


def opening_review(event, demo=False):
    day = dt.date.fromisoformat(event["day"])
    if day.weekday() > 4:
        raise ValueError("No weekend opening review.")
    index, vol = path_stats(event["benchmark"])
    seen = set()
    rows = []
    for item in event["rows"]:
        sym = item["symbol"]
        if not re.fullmatch(r"[A-Z0-9-]{1,18}\.PA", sym) or sym in seen:
            raise ValueError("Invalid or repeated Paris listing.")
        seen.add(sym)
        prices = item["prices"]
        ret, rv = path_stats(prices)
        if not all(
            valid_number(item[k]) and item[k] > 0 for k in ("volume", "usual_volume")
        ):
            raise ValueError("Missing or invalid opening volume.")
        ratio = item["volume"] / item["usual_volume"]
        if ret <= max(index, 0) or ratio < 1.25:
            continue
        eps = item.get("earnings_growth_pct")
        days = item.get("earnings_days")
        spread = item.get("spread_bps")
        warns = []
        if not valid_number(eps):
            warns.append("Earnings growth missing")
        elif eps < 0:
            warns.append("Earnings growth is negative")
        if not valid_number(days) or days < 0:
            warns.append("earnings date unverified")
        elif days <= 7:
            warns.append("earnings within seven calendar days")
        guard = []
        if not valid_number(spread) or not 0 <= spread <= 20:
            guard.append("spread missing or above 20 bps")
        if rv > 2:
            guard.append("opening volatility above 2%")
        if vol > 1.5 or index <= -1:
            guard.append("market risk limit")
        rows.append(
            dict(
                symbol=sym,
                prices=prices,
                price=prices[-1],
                date=event["day"],
                move=ret,
                volatility=rv,
                ratio=ratio,
                spread=spread if valid_number(spread) else None,
                growth=eps if valid_number(eps) else None,
                earnings=days if valid_number(days) else None,
                rank=(ret - index) * min(ratio, 3),
                checks=warns,
                limits=guard,
                decision="Pass" if warns or guard else "Review",
            )
        )
    rows = sorted(rows, key=lambda r: (-r["rank"], r["symbol"]))[:5]
    accepted = [r["symbol"] for r in rows if r["decision"] == "Review"]

    def issues(key, empty):
        return (
            " · ".join(r["symbol"] + " " + ", ".join(r[key]) for r in rows if r[key])
            or empty
        )

    steps = [
        [
            "Market",
            f"09:00 to 09:30 in Paris. Benchmark {index:+.2f}%. Realized volatility {vol:.2f}%. {len(seen)} listings checked.",
        ],
        ["Momentum", ", ".join(r["symbol"] for r in rows) or "No qualifying momentum."],
        [
            "Fundamentals",
            issues(
                "checks",
                (
                    "No earnings date or growth flags among the candidates."
                    if rows
                    else "No names to check."
                ),
            ),
        ],
        [
            "Risk",
            issues(
                "limits",
                (
                    "No spread or volatility limit breached."
                    if rows
                    else "No exposure proposed."
                ),
            ),
        ],
        [
            "Trader",
            (
                ("For manual review · " + ", ".join(accepted))
                if accepted
                else "No setup cleared all checks."
            ),
        ],
    ]
    return dict(
        day=day.isoformat(),
        demo=demo,
        index=index,
        vol=vol,
        total=len(seen),
        rows=rows,
        accepted=accepted,
        steps=steps,
    )


def store_opening(db, session, folder, now, demo=False):
    quant_tables(db)
    if demo:
        event = synthetic_opening()
        stamp = dt.datetime(2026, 12, 15, 9, 30, 1, tzinfo=PARIS)
    else:
        path = folder / "opening.json"
        if not path.is_file():
            return False
        if path.is_symlink() or path.stat().st_size > 5_000_000:
            raise ValueError("Invalid opening feed.")
        event = json.loads(path.read_text())
        stamp = now.astimezone(PARIS)
        cutoff = dt.datetime.combine(stamp.date(), dt.time(9, 30), PARIS)
        if stamp < cutoff or event["day"] != stamp.date().isoformat():
            return False
        if (stamp - cutoff).total_seconds() > 300:
            return False
        if event.get("interval_ends") != [
            "09:05",
            "09:10",
            "09:15",
            "09:20",
            "09:25",
            "09:30",
        ]:
            raise ValueError("The opening interval grid is incomplete.")
        asof = dt.datetime.fromisoformat(event["asof"])
        if asof.tzinfo is None or asof != cutoff:
            raise ValueError("Check the session clock and data timestamp.")
    if not event["rows"]:
        raise ValueError("Empty stock universe.")
    result = opening_review(event, demo)
    with db:
        cursor = db.execute(
            "INSERT OR IGNORE INTO sq_opening VALUES(?,?,?,?)",
            (
                session,
                event["day"],
                stamp.isoformat(),
                json.dumps(result, allow_nan=False),
            ),
        )
    return cursor.rowcount == 1


# Adapted from QuantMar qmlib/signals.py (MIT, engines/quantmar-LICENSE).
# The newest calendar month is excluded even on its last trading day.
def monthly_signals(bars):
    import statistics

    if not bars:
        return None

    def month(b):
        d = dt.date.fromisoformat(b["date"])
        return 12 * d.year + d.month

    newest = month(bars[-1])
    by_month = {}
    for b in reversed(bars):
        m = month(b)
        if m < newest - 13:
            break
        if m < newest:
            by_month.setdefault(m, b)
    if len(by_month) != 13 or any(b.get("volume", 0) <= 0 for b in by_month.values()):
        return None
    months = [by_month[m] for m in range(newest - 13, newest)]
    adjusted = [b.get("adjusted_close") is not None for b in months]
    if any(adjusted) and not all(adjusted):
        return None
    field = "adjusted_close" if all(adjusted) else "close"
    p = [b[field] for b in months]
    returns = [100 * (r / l - 1) for l, r in zip(p, p[1:])]
    return dict(
        through=months[-1]["date"],
        adjusted=all(adjusted),
        momentum=100 * (p[-2] / p[0] - 1),
        reversal=-returns[-1],
        volatility=statistics.stdev(returns),
    )


def factors(c, symbols):
    if (
        not isinstance(symbols, list)
        or not 1 <= len(symbols) <= 20
        or not all(isinstance(s, str) and len(s) <= 24 for s in symbols)
    ):
        raise ValueError("Choose up to 20 listings.")
    result = {}
    for s in symbols:
        row = c.db.execute("SELECT bars FROM series WHERE symbol=?", (s,)).fetchone()
        result[s] = monthly_signals(json.loads(row[0])) if row else None
    return dict(factors=result)


def desk_universe(c):
    values = list(c.market_data()["rows"])
    rows = []
    for q in values:
        row = {
            key: q.get(key)
            for key in (
                "symbol",
                "name",
                "sector",
                "ccy",
                "date",
                "change",
                "price",
                "trend",
                "month",
                "strength",
                "status",
                "turnover",
            )
        }
        rows.append(row)
    rows.sort(key=lambda q: -(q["turnover"] or 0))
    return dict(
        rows=rows,
        regions=c.pulse([], headlines=False)["regions"],
        book=c.tool("book"),
        watches=c.tool("watchlist"),
    )


def regular_session(symbol):
    if symbol.endswith(".PA"):
        return PARIS, dt.time(17, 35)
    return ZoneInfo("America/New_York"), dt.time(16)


def last_complete_day(symbol, now):
    zone, close = regular_session(symbol)
    local = now.astimezone(zone)
    return (local.date() - dt.timedelta(days=int(local.time() < close))).isoformat()


def review_calls(c, now=None):
    now = now or dt.datetime.now(UTC)
    # The quote is the observed price in the message. Do not treat it as a fill.
    messages = c.db.execute(
        """SELECT m.id,m.at,m.body FROM ot_messages m JOIN ot_threads t ON t.id=m.thread
       WHERE t.session=? AND (json_extract(m.body,'$.computer') IS NOT NULL OR json_extract(m.body,'$.scan') IS NOT NULL)
       AND (? IS NULL OR json_extract(m.body,'$.artifact.area')=?)
       ORDER BY m.id DESC LIMIT 100""",
        (c.session, getattr(c, "area", None), getattr(c, "area", None)),
    ).fetchall()
    output = []
    for i, stamp, body in messages:
        a = json.loads(body)
        for q in a.get("quotes", []):
            output.append(
                ("brief-" + str(i), stamp, q, "Screen" if a.get("scan") else "Research")
            )
    for d, stamp, body in c.db.execute(
        "SELECT day,recorded,body FROM sq_opening WHERE session=? ORDER BY day DESC LIMIT 100",
        (c.session,),
    ):
        for q in json.loads(body)["rows"]:
            output.append(("paris-" + d, stamp, q, q["decision"]))
    history = {}
    rows = []
    for ref, stamp, q, verdict in sorted(output, key=lambda t: t[1], reverse=True):
        symbol = q["symbol"]
        area = getattr(c, "area", None)
        if area and not symbol.endswith(".PA" if area == "fr" else ".US"):
            continue
        if not valid_number(q.get("price")) or q["price"] <= 0:
            continue
        zone, cutoff = regular_session(symbol)
        local = dt.datetime.fromisoformat(stamp).astimezone(zone)
        through = last_complete_day(symbol, now)
        if symbol not in history:
            record = c.db.execute(
                "SELECT bars FROM series WHERE symbol=?", (symbol,)
            ).fetchone()
            history[symbol] = json.loads(record[0]) if record else []
        # First observed close strictly after publication. Missing session data is never imputed.
        first = local.date() + dt.timedelta(days=int(local.time() >= cutoff))
        bars = [
            b
            for b in history[symbol]
            if first.isoformat() <= b["date"] <= through
            and b.get("volume", 0) > 0
            and b["close"] > 0
            and dt.date.fromisoformat(b["date"]).weekday() < 5
            and (b["date"] > q["date"] or ref.startswith("paris-"))
        ]
        if c.demo and ref.startswith("paris-"):
            example = {
                "RIVE": [0.6, 1.4, 1.1],
                "PORT": [-0.4, 0.3, -0.6],
                "AUBE": [1.1, -0.7, -2.1],
                "ALPE": [0.2, 0.4, -0.1],
            }[symbol.split("-")[0]]
            bars = [
                dict(
                    date="2026-12-" + str(day),
                    close=q["price"] * (1 + example[idx] / 100),
                )
                for day, idx in [(15, 0), (16, 0), (17, 1), (18, 1), (21, 2)]
            ]
        marks = []
        for n in (1, 3, 5):
            if len(bars) < n:
                marks.append(None)
                continue
            b = bars[n - 1]
            marks.append(
                dict(
                    day=b["date"],
                    close=b["close"],
                    change=100 * (b["close"] / q["price"] - 1),
                )
            )
        rows.append(
            dict(
                ref=ref,
                at=stamp,
                verdict=verdict,
                symbol=symbol,
                price=q["price"],
                asof=q["date"],
                marks=marks,
            )
        )
    return rows


def refresh_prices(c, req, provider=None):
    if c.demo or req.get("confirmed") is not True:
        raise ValueError("Daily requests need confirmation in a research session.")
    key = provider.credential() if provider else credential()
    if not key:
        raise ValueError("Connect an EODHD key first.")
    raw = req.get("symbols", [])
    if (
        not isinstance(raw, list)
        or not 1 <= len(raw) <= 12
        or not all(
            isinstance(s, str) and re.fullmatch(r"[A-Z0-9-]{1,16}\.(?:US|PA)", s)
            for s in raw
        )
    ):
        raise ValueError("Use 1 to 12 full US or Paris tickers.")
    updated, missing = [], []
    for sym in dict.fromkeys(raw):
        try:
            with c.db:
                c.db.execute(
                    "INSERT INTO ot_source_usage(at,service,cost) VALUES(?,?,null)",
                    (dt.datetime.now(UTC).isoformat(), "EODHD daily attempt"),
                )
            url = (
                "https://eodhd.com/api/eod/"
                + sym
                + "?"
                + urllib.parse.urlencode(
                    dict(api_token=key, period="d", order="a", fmt="json")
                )
            )
            get = provider.fetch if provider else fetch
            bars = json.loads(get(url, timeout=18))
            if not isinstance(bars, list) or not bars or len(bars) > 25000:
                raise ValueError()
            expected = "EUR" if sym.endswith(".PA") else "USD"
            through = last_complete_day(sym, dt.datetime.now(UTC))
            if any(b["date"] > dt.datetime.now(UTC).date().isoformat() for b in bars):
                raise ValueError()
            bars = [b for b in bars if b["date"] <= through]
            if not bars or bars[-1]["volume"] <= 0:
                raise ValueError()
            # Use Rust's atomic bar validator and local indexing code. Never forward the API key.
            with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as tmp:
                json.dump(bars, tmp, allow_nan=False)
                tmp.flush()
                cmd = c.cmd + ["update-daily", sym, expected, tmp.name]
                env = {
                    k: v
                    for k, v in os.environ.items()
                    if not k.startswith(
                        (
                            "EODHD_",
                            "SLMAR_QUANT_EODHD",
                            "OPENROUTER_",
                            "SLMAR_QUANT_OPENROUTER",
                        )
                    )
                }
                subprocess.run(
                    cmd, check=True, env=env, capture_output=True, timeout=30
                )
            updated.append(sym)
        except Exception:
            missing.append(sym)
    c.market = None
    return dict(updated=updated, missing=missing)


def markets_request(c, req):
    if req.get("op") == "daily_prices":
        return refresh_prices(c, req)
    op = req["op"]
    folder = c.path.parent
    quant_tables(c.db)
    if op == "factors":
        return factors(c, req.get("symbols"))
    if op == "equities":
        return desk_universe(c)
    if op == "comment":
        comment = clean(req.get("comment", ""), 1200).strip()
        ref = req.get("ref", "")
        if not comment or re.search(SECRET_PATTERN, comment):
            raise RequestError("Write a comment without credentials.")
        if not any(row["ref"] == ref for row in review_calls(c)):
            raise RequestError("Unknown observation.")
        with c.db:
            c.db.execute(
                "INSERT INTO sq_feedback(session,ref,at,comment) VALUES(?,?,?,?)",
                (c.session, ref, dt.datetime.now(UTC).isoformat(), comment),
            )
        return dict(saved=True)
    if op == "opening":
        warning = ""
        if req.get("day") is not None:
            row = c.db.execute(
                "SELECT recorded,body FROM sq_opening WHERE session=? AND day=?",
                (c.session, req["day"]),
            ).fetchone()
            if not row:
                raise RequestError("Opening unavailable in this session.")
            return dict(
                report=json.loads(row[1]),
                at=row[0],
                warning="Archived opening review.",
                ref="paris-" + req["day"],
            )
        try:
            store_opening(c.db, c.session, folder, dt.datetime.now(UTC), c.demo)
        except (ValueError, TypeError, OSError, KeyError, OverflowError):
            warning = (
                "Opening feed rejected. Check times, symbols, coverage and volumes."
            )
        row = c.db.execute(
            "SELECT day,recorded,body FROM sq_opening WHERE session=? ORDER BY day DESC LIMIT 1",
            (c.session,),
        ).fetchone()
        if not row:
            return dict(
                warning=warning
                or "No complete Paris opening recorded. This screen waits for six dated five-minute bars from an intraday feed."
            )
        archived = not c.demo and row[0] != dt.datetime.now(PARIS).date().isoformat()
        if archived:
            warning = (
                "Archived review. No complete opening recorded today. " + warning
            ).strip()
        prior = c.db.execute(
            "SELECT ref,comment FROM sq_feedback WHERE session=? AND ref LIKE 'paris-%' AND ref<? ORDER BY id DESC LIMIT 1",
            (c.session, "paris-" + row[0]),
        ).fetchone()
        return dict(
            report=json.loads(row[2]),
            at=row[1],
            warning=warning,
            ref="paris-" + row[0],
            prior=prior,
        )
    notes = c.db.execute(
        "SELECT ref,at,comment FROM sq_feedback WHERE session=? ORDER BY id DESC LIMIT 250",
        (c.session,),
    ).fetchall()
    return dict(rows=review_calls(c), notes=notes)
