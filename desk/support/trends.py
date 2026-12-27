"""Local daily trend reviews. Only an explicit user action can pin or archive a thesis."""

import datetime as dt
import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing

# In the binary the calendar and local data adapters are already embedded.
if "trading" not in globals():
    import runpy
    from pathlib import Path
    from universe import price_lake

    calendar = runpy.run_path(
        str(Path(__file__).resolve().parents[1] / "engines/paper_fund/sessions.py")
    )
    trading, following = calendar["trading"], calendar["following"]


def trend_bar_valid(b):
    def positive(value):
        return type(value) in (float, int) and 0 < value < 1e16

    return (
        not b.get("flag")
        and all(positive(b.get(k)) for k in ("open", "high", "low", "close", "volume"))
        and b["low"] <= min(b["open"], b["close"])
        and b["high"] >= max(b["open"], b["close"])
    )


def trend_facts(bars):
    """Use only the last 50 sessions. The channel and volume baseline exclude today."""
    closes = [b["close"] for b in bars]
    last = bars[-1]
    price = last["close"]
    fast = math.fsum(closes[-20:]) / 20
    slow = math.fsum(closes[-50:]) / 50
    slope = fast - math.fsum(closes[-25:-5]) / 20
    prior = bars[-21:-1]
    high = max(b["high"] for b in prior)
    low = min(b["low"] for b in prior)
    volume = last["volume"] / (math.fsum(b["volume"] for b in prior) / 20)
    atr = (
        math.fsum(
            max(b["high"], a["close"]) - min(b["low"], a["close"])
            for a, b in zip(bars[-15:-1], bars[-14:])
        )
        / 14
    )
    move = 100 * (price / closes[-6] - 1)
    if price > fast > slow and slope > 0:
        side = "long"
    elif price < fast < slow and slope < 0:
        side = "short"
    else:
        side = None
    long = side == "long"
    outside = price > high if long else price < low
    retested = last["low"] <= fast if long else last["high"] >= fast
    fading = move <= 0 if long else move >= 0
    if not side:
        setup = "Mixed"
    elif outside:
        setup = "Breakout" if long else "Breakdown"
    elif retested:
        setup = "Retest"
    elif fading:
        setup = "Pullback"
    else:
        setup = "Continuation"
    return dict(
        side=side,
        setup=setup,
        move=move,
        fast=fast,
        slow=slow,
        slope=slope,
        high=high,
        low=low,
        volume=volume,
        atr=atr,
        stretch=(price - fast) / atr if atr else None,
        low3=min(b["low"] for b in bars[-3:]),
        high3=max(b["high"] for b in bars[-3:]),
    )


def trend_row(symbol, packet, lake, area, demo):
    """Do not combine a raw lake series with an adjusted series or skip flagged bars."""
    record = packet["stocks"].get(symbol, {})
    q = record.get("quote", {})
    bars = record.get("bars", [])
    expected = packet[area]
    currency = "EUR" if area == "fr" else "USD"
    reason = q.get("quality") or ""
    if q and q["ccy"] != currency:
        reason = "Check listing currency"
    source = q.get("source")
    adjusted = bool(q.get("adjusted"))
    split = None
    if lake is not None:
        raw = lake.execute(
            """SELECT date,open,high,low,close,volume,flag FROM bars
               WHERE code=? ORDER BY date DESC LIMIT 126""",
            (symbol[:-3],),
        ).fetchall()
        if raw and (not bars or raw[0][0] > bars[-1]["date"]):
            bars = [
                dict(zip(("date", "open", "high", "low", "close", "volume", "flag"), b))
                for b in reversed(raw)
            ]
            source, adjusted, reason = "Local price archive", False, ""
            split = lake.execute(
                "SELECT 1 FROM splits WHERE code=? AND date>? AND date<=? LIMIT 1",
                (symbol[:-3], bars[-50:][0]["date"], bars[-1]["date"]),
            ).fetchone()
    row = dict(symbol=symbol, ccy=currency, source=source, adjusted=adjusted)
    if not bars:
        return dict(row, problem="No local daily bars")
    row["date"] = bars[-1]["date"]
    if not demo and not expected:
        reason = "Unverified exchange calendar"
    elif not demo and row["date"] != expected:
        reason = "Off date · expected " + expected
    elif len(bars) < 50:
        reason = "Need 50 daily bars"
    elif split:
        reason = "Split in raw prices"
    window = bars[-50:]
    if not reason:
        if not all(trend_bar_valid(b) for b in window):
            reason = "Check prices or volume"
        elif not demo:
            try:
                first = dt.date.fromisoformat(window[0]["date"])
                if not trading(area, first) or any(
                    following(area, a["date"]) != b["date"]
                    for a, b in zip(window, window[1:])
                ):
                    reason = "Missing or unexpected session"
            except ValueError:
                reason = "Unverified exchange calendar"
        if not reason:
            for a, b in zip(window[-2::-1], window[:0:-1]):
                if abs(b["close"] - a["close"]) >= 0.15 * a["close"]:
                    reason = "Check large daily move"
                    row["anomaly"] = dict(
                        date=b["date"],
                        previous_date=a["date"],
                        before=a["close"],
                        after=b["close"],
                        change=b["close"] / a["close"] - 1,
                    )
                    break
    if reason:
        return dict(row, problem=reason)
    facts = trend_facts(window)
    if not facts["atr"]:
        return dict(row, problem="No recent price range")
    # Keep a continuous, clean chart even if older lake history contains a flag.
    start = max(
        (i + 1 for i, b in enumerate(bars) if not trend_bar_valid(b)), default=0
    )
    row.update(
        facts=facts,
        price=bars[-1]["close"],
        bars=bars[start:],
        stamp=hashlib.sha256(
            json.dumps([source, window], sort_keys=True).encode()
        ).hexdigest(),
    )
    return row


def review_path(plan, row):
    """Compare completed closes with the levels known *before* each session."""
    result = dict(state="Watching", path=[], level=plan["stop"])
    if row.get("problem"):
        return dict(result, state="Check data")
    bars = row["bars"]
    idx = next((i for i, b in enumerate(bars) if b["date"] == plan["date"]), None)
    if (
        idx is None
        or idx < 2
        or plan["source"] != row["source"]
        or plan["adjusted"] != row["adjusted"]
        or not math.isclose(bars[idx]["close"], plan["price"], rel_tol=1e-8)
        or any(
            not math.isclose(bar[key], original[key], rel_tol=1e-8)
            for bar, original in zip(bars[idx - 2 : idx + 1], plan["anchor"])
            for key in ("high", "low", "close")
        )
    ):
        return dict(result, state="Check price history")
    long = plan["side"] == "long"
    direction = 1 if long else -1
    for i in range(idx + 1, min(len(bars), idx + 1 + plan["days"])):
        b = bars[i]
        if b["date"] != plan["dates"][i - idx - 1]:
            return dict(result, state="Check price history")
        mark = dict(date=b["date"], close=b["close"], level=result["level"])
        result["path"].append(mark)
        if direction * (b["close"] - result["level"]) <= 0:
            result["state"] = mark["state"] = "Invalidated"
            break
        if (
            not result.get("confirmed")
            and direction * (b["close"] - plan["trigger"]) > 0
        ):
            result["confirmed"] = b["date"]
            result["state"] = "Confirmed"
        mark["state"] = result["state"]
        if i - idx == plan["days"]:
            result["state"] = "Review due" if result.get("confirmed") else "Expired"
            break
        if result.get("confirmed") and plan["trail"]:
            window = bars[i - 2 : i + 1]
            if long:
                result["level"] = max(result["level"], min(x["low"] for x in window))
            else:
                result["level"] = min(result["level"], max(x["high"] for x in window))
    return result


def pin_trend(req, row):
    if row.get("problem") or req.get("stamp") != row.get("stamp"):
        raise ValueError("Prices changed or unavailable. Refresh the review.")
    days, side = req.get("days"), req.get("side")
    trigger, stop = req.get("trigger"), req.get("stop")
    trail = req.get("trail")
    note = req.get("note")
    if type(days) is not int or not 2 <= days <= 5 or type(trail) is not bool:
        raise ValueError("Choose 2 to 5 sessions and a trailing rule.")
    if side not in ("long", "short") or not all(
        type(x) in (float, int) and 0 < x < 1e10 for x in (trigger, stop)
    ):
        raise ValueError("Check direction and price levels.")
    price = row["price"]
    if not (stop < price <= trigger if side == "long" else trigger <= price < stop):
        raise ValueError(
            "Keep the trigger and invalidation on opposite sides of the close."
        )
    if not isinstance(note, str) or not note.strip() or len(note) > 400:
        raise ValueError("Write a thesis in 1 to 400 characters.")
    dates = []
    date = row["date"]
    for _ in range(days):
        date = following(req["area"], date)
        dates.append(date)
    return dict(
        **{
            k: row[k]
            for k in ("symbol", "date", "price", "source", "adjusted", "stamp", "facts")
        },
        days=days,
        dates=dates,
        anchor=[{k: b[k] for k in ("high", "low", "close")} for b in row["bars"][-3:]],
        side=side,
        trigger=trigger,
        stop=stop,
        trail=trail,
        note=note.strip(),
    )


def trend_list(c, suffix, active, selected):
    names = {sym: "Tracking" for sym in active}
    if c.db.execute("SELECT 1 FROM sqlite_master WHERE name='sq_watchlist'").fetchone():
        for (symbol,) in c.db.execute(
            """SELECT symbol FROM sq_watchlist WHERE session=? AND area=?
               ORDER BY added DESC LIMIT 20""",
            (c.session, c.area),
        ):
            names.setdefault(symbol, "Watchlist")
    # Practice baskets and daily chart examples use different invented tickers.
    for card in c.desk_rows:
        if card.get("latest") and not card.get("sample"):
            for pick in card["picks"]:
                names.setdefault(pick["symbol"], "Desk " + card["side"])
    quotes = sorted(
        (
            q
            for q in c.market_data()["rows"]
            if q["symbol"].endswith(suffix)
            and q["symbol"] not in ("SPY.US", "CAC.PA")
            and not (c.demo and q["symbol"] == "INDEX-DEMO" + suffix)
        ),
        key=lambda q: -(q.get("turnover") or 0),
    )
    for q in quotes[:12]:
        names.setdefault(q["symbol"], "Practice" if c.demo else "Turnover")
    if selected:
        names.setdefault(selected, "Chart")
    return names


def trend_request(c, req):
    area = req.get("area")
    if area not in ("us", "fr") or area != c.area:
        raise ValueError("Choose the matching market desk.")
    suffix, proxy = (".US", "SPY.US") if area == "us" else (".PA", "CAC.PA")
    if c.demo:
        proxy = "INDEX-DEMO" + suffix
    symbol = req.get("symbol")
    if symbol is not None or req["op"] not in ("trends", "trend_batch"):
        if not isinstance(symbol, str) or not re.fullmatch(
            r"[A-Z0-9._-]{1,28}" + re.escape(suffix), symbol
        ):
            raise ValueError("Choose a ticker from this market.")
    db = c.db
    db.execute("""CREATE TABLE IF NOT EXISTS sq_trends(
        id INTEGER PRIMARY KEY, session TEXT, area TEXT, symbol TEXT, at TEXT,
        body TEXT, archived TEXT, review TEXT)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS sq_trends_active ON
        sq_trends(session,area,symbol) WHERE archived IS NULL""")
    owner = (c.session, area)
    active = {
        s: dict(json.loads(body), id=i, at=stamp)
        for i, s, stamp, body in db.execute(
            """SELECT id,symbol,at,body FROM sq_trends WHERE session=? AND area=?
               AND archived IS NULL ORDER BY id DESC""",
            owner,
        )
    }
    if req["op"] == "trend_batch":
        requested = req.get("symbols")
        if (
            not isinstance(requested, list)
            or not 1 <= len(requested) <= 48
            or not all(
                isinstance(t, str)
                and re.fullmatch(r"[A-Z0-9._-]{1,28}" + re.escape(suffix), t)
                for t in requested
            )
        ):
            raise ValueError("Check ticker list.")
        names = dict.fromkeys(requested, "Briefing")
    elif req["op"] == "trends":
        names = trend_list(c, suffix, active, symbol)
    else:
        names = {symbol: "Chart"}
    symbols = list(dict.fromkeys([proxy, *names]))
    packet = dict(stocks={})
    for i in range(0, len(symbols), 64):
        data = c.tool("trend_bars", symbols=symbols[i : i + 64])
        packet["stocks"].update(data["stocks"])
        packet[area] = data[area]
    with closing(price_lake(c, area) or sqlite3.connect(":memory:")) as lake:
        lake.execute("BEGIN")
        source = (
            lake
            if lake.execute("SELECT 1 FROM sqlite_master WHERE name='bars'").fetchone()
            else None
        )
        rows = {s: trend_row(s, packet, source, area, c.demo) for s in symbols}
    bench = rows[proxy]
    for s, label in names.items():
        row = rows[s]
        row["origin"] = label
        for card in c.desk_rows:
            if (
                card.get("latest")
                and not card.get("sample")
                and (card.get("currentVeto") or card.get("status") == "NO-GO")
                and any(p["symbol"] == s for p in card["picks"])
            ):
                row["veto"] = card["side"].capitalize() + " basket · NO-GO"
        if not row.get("problem") and not bench.get("problem") and s != proxy:
            dates = [b["date"] for b in row["bars"][-6:]]
            if dates == [b["date"] for b in bench["bars"][-6:]]:
                row["facts"]["relative"] = row["facts"]["move"] - bench["facts"]["move"]
        if s in active:
            row["plan"] = active[s]
            row["review"] = review_path(active[s], row)
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    if req["op"] == "pin_trend":
        plan = pin_trend(req, rows[symbol])
        try:
            with db:
                db.execute(
                    "INSERT INTO sq_trends(session,area,symbol,at,body) VALUES(?,?,?,?,?)",
                    (*owner, symbol, now, json.dumps(plan, allow_nan=False)),
                )
        except sqlite3.IntegrityError:
            raise ValueError("A thesis is already pinned for this ticker.") from None
        return dict(saved=True)
    if req["op"] == "archive_trend":
        key = req.get("id")
        if type(key) is not int or active.get(symbol, {}).get("id") != key:
            raise ValueError("This thesis is no longer active.")
        note = req.get("note", "")
        if not isinstance(note, str) or len(note) > 400:
            raise ValueError("Keep the review under 401 characters.")
        final = dict(rows[symbol]["review"], note=note.strip())
        with db:
            changed = db.execute(
                """UPDATE sq_trends SET archived=?, review=? WHERE session=? AND area=?
                   AND symbol=? AND id=? AND archived IS NULL""",
                (now, json.dumps(final, allow_nan=False), *owner, symbol, key),
            )
            if not changed.rowcount:
                raise ValueError("This thesis is no longer active.")
        return dict(saved=True)
    if req["op"] in ("trend_detail", "trend_batch"):
        return dict(rows=[rows[name] for name in names])
    history = [
        dict(plan=json.loads(body), archived=at, review=json.loads(review))
        for body, at, review in db.execute(
            """SELECT body,archived,review FROM sq_trends WHERE session=? AND area=?
               AND archived IS NOT NULL ORDER BY archived DESC LIMIT 20""",
            owner,
        )
    ]
    return dict(
        rows=[rows[s] for s in names],
        proxy=proxy,
        history=history,
        expected=packet[area],
        demo=c.demo,
    )
