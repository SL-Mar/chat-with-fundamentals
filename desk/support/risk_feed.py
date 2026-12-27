"""Bounded EODHD refresh for one desk. Only called after explicit opt-in."""

import datetime as dt
import json
import re
import urllib.parse

if __name__ != "__main__":
    from sources import credential, fetch, one_line
    from digest import BENCHMARK_NEWS


def refresh_risk(
    db,
    card,
    *,
    confirmed=False,
    scheduled=False,
    provider=None,
    batch=False,
    clock=None
):
    if not confirmed or card.get("sample") or card.get("area") not in BENCHMARK_NEWS:
        raise ValueError("Confirm the EODHD checks for a research desk.")
    symbols = [p["symbol"] for p in card["picks"]]
    area = card["area"]
    suffix = ".PA" if area == "fr" else ".US"
    if (
        (not 1 <= len(symbols) <= (10 if batch and scheduled else 5))
        or len(set(symbols)) != len(symbols)
        or not all(
            re.fullmatch(r"[A-Z0-9._-]{1,24}", s) and s.endswith(suffix)
            for s in symbols
        )
    ):
        raise ValueError("Check the desk candidates first.")
    key = provider.credential() if provider else credential()
    if not key:
        raise ValueError("Connect EODHD first.")
    if scheduled:
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS sq_risk_refresh(area TEXT, day TEXT, PRIMARY KEY(area,day))"
            )
            if not db.execute(
                "INSERT OR IGNORE INTO sq_risk_refresh VALUES(?,?)",
                (area, card["sessionDay"]),
            ).rowcount:
                return
    now = clock() if clock else dt.datetime.now(dt.timezone.utc)
    get = provider.fetch if provider else fetch

    def request(endpoint, **params):
        with db:
            db.execute(
                "INSERT INTO ot_source_usage(at,service,cost) VALUES(?,?,null)",
                (now.isoformat(), "EODHD " + endpoint + " attempt"),
            )
        params.update(api_token=key, fmt="json")
        # Never pass an exception or URL carrying a key to logs or the browser.
        try:
            return json.loads(
                get(
                    "https://eodhd.com/api/"
                    + endpoint
                    + "?"
                    + urllib.parse.urlencode(params),
                    timeout=7,
                )
            )
        except Exception:
            return None

    today = dt.date.fromisoformat(card["sessionDay"])
    data = request(
        "calendar/earnings",
        symbols=",".join(symbols),
        **{"from": str(today), "to": str(today + dt.timedelta(days=120))}
    )
    earnings = {s: [] for s in symbols}
    try:
        for event in data["earnings"]:
            code = event["code"]
            if code in earnings:
                day = dt.date.fromisoformat(event["report_date"])
                if day >= today:
                    earnings[code].append(day.isoformat())
    except (TypeError, KeyError, ValueError):
        earnings = {s: [] for s in symbols}
    # Failed coverage must invalidate previous clean checks, even on a partial refresh.
    with db:
        for symbol, dates in earnings.items():
            db.execute(
                "INSERT OR REPLACE INTO ot_sources VALUES(?,?,?,?)",
                (
                    "EODHD desk earnings",
                    symbol,
                    now.timestamp(),
                    json.dumps(dict(earnings=min(dates, default=None))),
                ),
            )
    for symbol in ["general", BENCHMARK_NEWS[area]] + symbols:
        rows = request(
            "news", limit=30, **({} if symbol == "general" else {"s": symbol})
        )
        stories = []
        if isinstance(rows, list):
            for item in rows[:30]:
                try:
                    date = dt.datetime.fromisoformat(item["date"])
                    if date.tzinfo is None:
                        date = date.replace(tzinfo=dt.timezone.utc)
                    title = (
                        one_line(item["title"], 240)
                        if isinstance(item["title"], str)
                        else ""
                    )
                    received = clock() if clock else dt.datetime.now(dt.timezone.utc)
                    if title and dt.timedelta(0) <= received - date <= dt.timedelta(
                        hours=48
                    ):
                        stories.append(dict(date=date.isoformat(), title=title))
                except (TypeError, KeyError, ValueError):
                    continue
        with db:
            db.execute(
                "INSERT OR REPLACE INTO ot_sources VALUES(?,?,?,?)",
                (
                    "EODHD desk headlines",
                    symbol,
                    now.timestamp(),
                    json.dumps(dict(news=stories)),
                ),
            )
