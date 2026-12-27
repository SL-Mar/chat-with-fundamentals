"""Read the configured listing and price archives without network access."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3


def price_lake(c, area):
    if c.demo or area not in ("fr", "us"):
        return None
    try:
        config = json.loads((c.path.parent / "desks.json").read_bytes())
        path = Path(config[area]).expanduser().resolve()
        return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        return None


def listed_bars(db, code, limit):
    return [
        dict(zip(("date", "open", "high", "low", "close", "volume"), r))
        for r in reversed(
            db.execute(
                """SELECT date,open,high,low,close,volume FROM bars WHERE code=? AND close>0 AND open>0 AND high>=low AND low>0 AND volume>0 AND flag IS NULL ORDER BY date DESC LIMIT ?""",
                (code, limit),
            ).fetchall()
        )
    ]


def universe_page(c, req):
    area = req.get("area")
    if area not in ("us", "fr"):
        raise ValueError("Choose a stock market")
    suffix = ".PA" if area == "fr" else ".US"
    query = str(req.get("search", "")).strip().casefold()[:90]
    offset = req.get("offset", 0)
    if type(offset) != int or not 0 <= offset <= 100000:
        raise ValueError("Invalid page")
    full = {
        q["symbol"]: q for q in c.market_data()["rows"] if q["symbol"].endswith(suffix)
    }
    rows = {
        s: dict(
            symbol=s, name=q.get("name") or s, sector=q.get("sector") or "", full=True
        )
        for s, q in full.items()
    }
    active = set()
    with closing(price_lake(c, area) or sqlite3.connect(":memory:")) as db:
        try:
            active = {
                s + suffix
                for s, in db.execute(
                    "SELECT code FROM bars WHERE date=(SELECT MAX(date) FROM sessions) AND volume>0 AND close>0 AND flag IS NULL"
                )
            }
            for code, name, sector in db.execute(
                "SELECT code,name,sector FROM listing LEFT JOIN sector USING(code)"
            ):
                symbol = code + suffix
                rows.setdefault(
                    symbol,
                    dict(
                        symbol=symbol,
                        name=name or symbol,
                        sector=sector or "",
                        full=False,
                    ),
                )
            for symbol in active:
                rows.setdefault(
                    symbol, dict(symbol=symbol, name=symbol, sector="", full=False)
                )
        except sqlite3.Error:
            active = set()
        found = [
            q
            for q in rows.values()
            if not query
            or query in " ".join((q["symbol"], q["name"], q["sector"])).casefold()
        ]

        def sort(row):
            s = row["symbol"]
            return (
                s.split(".")[0].casefold() != query,
                not row["full"],
                s not in active,
                -(full.get(s, {}).get("turnover") or 0),
                s,
            )

        page = sorted(found, key=sort)[offset : offset + 32]
        for q in page:
            s = q["symbol"]
            if q["full"]:
                result = c.db.execute(
                    "SELECT bars FROM series WHERE symbol=?", (s,)
                ).fetchone()
                bars = json.loads(result[0])[-21:] if result else []
            else:
                bars = listed_bars(db, s[:-3], 21)
            if bars:
                recent = [b["close"] for b in bars]
                q.update(
                    date=bars[-1]["date"],
                    recent=recent,
                    price=recent[-1],
                    change=(
                        100 * (recent[-1] / recent[-2] - 1)
                        if len(recent) > 1 and recent[-2] > 0
                        else None
                    ),
                )
        return dict(total=len(rows), matches=len(found), rows=page, full=len(full))


def market_sidebar(c, req):
    """Report coverage and manage each desk's private list without fetching data."""
    area = req.get("area")
    if area not in ("us", "fr") or area != c.area:
        raise ValueError("Select the matching financial desk.")
    suffix = ".PA" if area == "fr" else ".US"
    db = c.db
    db.execute(
        """CREATE TABLE IF NOT EXISTS sq_watchlist(
        session TEXT,area TEXT,symbol TEXT,added TEXT,PRIMARY KEY(session,area,symbol))"""
    )
    now = dt.datetime.now(dt.timezone.utc)
    if req.get("op") == "watch":
        sym = req.get("symbol")
        if not isinstance(sym, str) or not re.fullmatch(
            r"[A-Z0-9._-]{1,28}" + re.escape(suffix), sym
        ):
            raise ValueError("Use a symbol from this market.")
        if req.get("action") == "add":
            if not any(
                row["symbol"] == sym
                for row in universe_page(c, dict(area=area, search=sym[:-3]))["rows"]
            ):
                raise ValueError("Unknown listing.")
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO sq_watchlist VALUES(?,?,?,?)",
                    (c.session, area, sym, now.isoformat()),
                )
        elif req.get("action") == "remove":
            with db:
                db.execute(
                    "DELETE FROM sq_watchlist WHERE session=? AND area=? AND symbol=?",
                    (c.session, area, sym),
                )
        else:
            raise ValueError("Unknown watchlist action.")
    watch = []
    full = {
        q["symbol"]: q for q in c.market_data()["rows"] if q["symbol"].endswith(suffix)
    }
    daily = {
        s: q.get("date")
        for s, q in full.items()
        if q.get("date") and q.get("volume", 0) > 0
    }
    with closing(price_lake(c, area) or sqlite3.connect(":memory:")) as lake:
        has_lake = lake.execute(
            "SELECT 1 FROM sqlite_master WHERE name='bars'"
        ).fetchone()
        if has_lake:
            for code, stamp in lake.execute(
                """SELECT code,date FROM bars WHERE date=(SELECT MAX(date) FROM sessions)
                AND open>0 AND close>0 AND high>=low AND low>0 AND volume>0 AND flag IS NULL"""
            ):
                daily[code + suffix] = max(stamp, daily.get(code + suffix, ""))
        for (sym,) in db.execute(
            "SELECT symbol FROM sq_watchlist WHERE session=? AND area=? ORDER BY added DESC",
            (c.session, area),
        ):
            q = full.get(sym, {})
            bars = listed_bars(lake, sym[:-3], 2) if has_lake else []
            stamp = q.get("date") or ""
            price = q.get("price")
            if bars and bars[-1]["date"] >= stamp:
                price, stamp = bars[-1]["close"], bars[-1]["date"]
            watch.append(
                dict(symbol=sym, price=price, date=stamp, name=q.get("name") or sym)
            )
    local = now.astimezone(ZONE_PARIS if area == "fr" else ZONE_NY)
    needed = dt.date.fromisoformat(last_complete_day("TEST" + suffix, now))
    try:
        while not trading(area, needed):
            needed -= dt.timedelta(days=1)
    except ValueError:
        needed = None
    dates = [d for d in daily.values() if d <= local.date().isoformat()]
    last = max(dates, default=None)
    fundamentals = []
    for q in full.values():
        try:
            if q.get("fund"):
                day = dt.date.fromisoformat(q["fundDate"][:10])
                if day <= local.date():
                    fundamentals.append(day)
        except (ValueError, TypeError, KeyError):
            continue
    fresh = sum(0 <= (local.date() - d).days <= 180 for d in fundamentals)
    checked = []
    covered = set()
    for symbol, at, body in db.execute(
        """SELECT query,at,body FROM ot_sources
        WHERE service IN ('EODHD headlines','EODHD desk headlines') AND query LIKE ? AND at<=?
        ORDER BY at DESC""",
        ("%" + suffix, now.timestamp()),
    ):
        checked.append(at)
        if now.timestamp() - at > 36 * 3600:
            continue
        try:
            for row in json.loads(body)["news"]:
                stamp = dt.datetime.fromisoformat(row["date"])
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=dt.timezone.utc)
                if row.get("title") and dt.timedelta(0) <= now - stamp <= dt.timedelta(
                    hours=48
                ):
                    covered.add(symbol)
                    break
        except (ValueError, KeyError, TypeError):
            continue

    def line(label, value, detail, ok):
        return dict(label=label, value=value, detail=detail, ok=bool(ok))

    return dict(
        watch=watch,
        summary=[
            line(
                "OHLCV",
                last or "Unavailable",
                f"{dates.count(last):,} tickers at last close",
                last and needed and last == needed.isoformat(),
            ),
            line(
                "News",
                (
                    dt.datetime.fromtimestamp(checked[0], local.tzinfo).strftime(
                        "%d %b %H:%M"
                    )
                    if checked
                    else "No checks"
                ),
                f"{len(covered):,} symbols with recent news",
                covered,
            ),
            line(
                "Fundamentals",
                str(max(fundamentals)) if fundamentals else "Unavailable",
                f"{fresh:,} of {len(full):,} profiles dated within 180 days",
                fresh,
            ),
        ],
    )


def price_only_chart(c, symbol, text):
    if c.demo or not re.fullmatch(r"[A-Z0-9._-]{1,28}\.(US|PA)", symbol):
        raise ValueError("Unavailable listing")
    area = "fr" if symbol.endswith(".PA") else "us"
    source = price_lake(c, area)
    if source is None:
        raise ValueError("Price archive unavailable.")
    with closing(source) as db:
        bars = listed_bars(db, symbol[:-3], 5000)
        name = db.execute(
            "SELECT name FROM listing WHERE code=?", (symbol[:-3],)
        ).fetchone()
    if not bars:
        raise ValueError("No complete local daily bars for " + symbol)
    n, u = granularity(text)
    if u in ("h", "m"):
        raise ValueError("This listing has daily prices only.")
    return dict(
        quote=dict(
            symbol=symbol,
            name=name[0] if name else symbol,
            ccy="EUR" if area == "fr" else "USD",
            adjusted=False,
            status="Local price archive",
            priceOnly=True,
        ),
        bars=regroup(bars, n, u),
        interval=str(n) + u,
        zone="session dates",
    )
