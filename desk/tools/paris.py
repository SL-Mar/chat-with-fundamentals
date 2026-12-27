"""An opt-in Paris opening review for the private instance. No order transport."""

from pathlib import Path
import argparse
import concurrent.futures
import datetime as dt
import json
import os
import re
import sqlite3
import statistics
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "support"))
from types import SimpleNamespace
import sources
from markets import PARIS, store_opening, quant_tables, valid_number, refresh_prices


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def opening_bars(symbol, bars, day):
    # EODHD /history returns closed one-minute bars with UTC millisecond start times.
    buckets = [{} for _ in range(6)]
    for b in bars:
        if b.get("s") != symbol or b.get("i") != "1m":
            continue
        at = dt.datetime.fromtimestamp(b["t"] / 1000, PARIS)
        if at.date() != day or at.hour != 9 or at.minute >= 30:
            continue
        bucket = buckets[at.minute // 5]
        if (
            at.second
            or at.microsecond
            or at.minute in bucket
            or not valid_number(b["v"])
            or b["v"] < 0
        ):
            raise ValueError("Invalid minute or volume")
        bucket[at.minute] = b
    if any(len(bucket) != 5 for bucket in buckets):
        raise ValueError("Missing or late opening prices")
    result = [buckets[0][0]["o"]] + [d[max(d)]["c"] for d in buckets]
    volume = sum(row["v"] for bucket in buckets for row in bucket.values())
    if not volume > 0:
        raise ValueError("No executed volume")
    return result, volume


def minute_history(key, sym):
    url = "https://ws.eodhistoricaldata.com/history?" + urllib.parse.urlencode(
        dict(market="eu", symbol=sym, api_token=key)
    )
    with urllib.request.build_opener(
        urllib.request.ProxyHandler({}), NoRedirect()
    ).open(url, timeout=12) as res:
        data = json.loads(res.read(4000000))
        if not isinstance(data, list):
            raise ValueError("No bars")
        return data


def spreads(key, symbols, cut):
    import websocket

    url = "wss://ws.eodhistoricaldata.com/ws/eu-quote?" + urllib.parse.urlencode(
        dict(api_token=key)
    )
    sock = websocket.create_connection(url, timeout=6, redirect_limit=0)
    out = {}
    try:
        if json.loads(sock.recv()).get("status_code") != 200:
            raise ValueError("Live access unavailable")
        sock.send(json.dumps(dict(action="subscribe", symbols=",".join(symbols))))
        until = time.monotonic() + 10
        while len(out) < len(symbols) and time.monotonic() < until:
            try:
                row = json.loads(sock.recv())
            except websocket.WebSocketTimeoutException:
                break
            sym = row.get("s")
            if sym not in symbols:
                continue
            if not 0 < row.get("bp", 0) <= row.get("ap", 0):
                continue
            timestamp = dt.datetime.fromtimestamp(row["t"] / 1000, PARIS)
            if (
                cut <= timestamp <= dt.datetime.now(PARIS)
                and (dt.datetime.now(PARIS) - timestamp).total_seconds() < 60
            ):
                out[sym] = 20000 * (row["ap"] - row["bp"]) / (row["ap"] + row["bp"])
    finally:
        sock.close()
    return out


def record(db, service):
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS ot_source_usage(at TEXT,service TEXT,cost REAL)"
        )
        db.execute(
            "INSERT INTO ot_source_usage VALUES(?,?,null)",
            (dt.datetime.now(dt.timezone.utc).isoformat(), "EODHD " + service),
        )


def collect(db, config, key, now):
    day = now.date()
    cutoff = now.replace(hour=9, minute=30, second=0, microsecond=0)
    if now.weekday() > 4 or not 0 <= (now - cutoff).total_seconds() < 240:
        raise ValueError("Outside the Paris capture window")
    if day.isoformat() in config.get("closed", []):
        raise ValueError("Closed session")
    symbols = list(dict.fromkeys(config["symbols"]))
    benchmark = config["benchmark"]
    if (
        not 1 <= len(symbols) <= 49
        or benchmark in symbols
        or not all(
            re.fullmatch(r"[A-Z0-9-]{1,18}\.PA", s) for s in symbols + [benchmark]
        )
    ):
        raise ValueError("Choose 1 to 49 Paris stocks and a separate .PA benchmark")
    if not key:
        raise ValueError("EODHD key required")
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS sq_capture(day TEXT PRIMARY KEY,started TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS sq_volume(symbol TEXT,day TEXT,vol REAL,PRIMARY KEY(symbol,day))"
        )
        if not db.execute(
            "INSERT OR IGNORE INTO sq_capture VALUES(?,?)",
            (day.isoformat(), now.isoformat()),
        ).rowcount:
            raise ValueError("Already attempted this session")
    # Reserve one attempt per endpoint. No automatic repeat after a failed provider call.
    for _ in symbols + [benchmark]:
        record(db, "minute history attempt")
    record(db, "live quote connection attempt")
    bars = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        book = pool.submit(spreads, key, symbols, cutoff)
        futures = {
            sym: pool.submit(minute_history, key, sym) for sym in [benchmark] + symbols
        }
        for sym, future in futures.items():
            try:
                bars[sym] = opening_bars(sym, future.result(), day)
            except Exception:
                continue
        try:
            quotes = book.result()
        except Exception:
            quotes = {}
    if benchmark not in bars:
        raise ValueError("No benchmark")
    rows = []
    for symbol in symbols:
        if symbol not in bars:
            continue
        prices, volume = bars[symbol]
        with db:
            db.execute(
                "INSERT INTO sq_volume VALUES(?,?,?)", (symbol, day.isoformat(), volume)
            )
        past = [
            row[0]
            for row in db.execute(
                "SELECT vol FROM sq_volume WHERE symbol=? AND day<? ORDER BY day DESC LIMIT 20",
                (symbol, day.isoformat()),
            )
        ]
        baseline = (
            statistics.median(past)
            if len(past) >= 5
            else config.get("usual_volume", {}).get(symbol)
        )
        if not baseline:
            continue
        data = db.execute(
            "SELECT stats FROM instruments WHERE symbol=?", (symbol,)
        ).fetchone()
        q = json.loads(data[0]) if data else {}
        eps = (q.get("fund") or {}).get("earnings_growth")
        date = q.get("fundDate")
        if not date or not 0 <= (day - dt.date.fromisoformat(date[:10])).days <= 180:
            eps = None
        earnings = config.get("earnings", {}).get(symbol)
        days = (dt.date.fromisoformat(earnings) - day).days if earnings else None
        rows.append(
            dict(
                symbol=symbol,
                prices=prices,
                volume=volume,
                usual_volume=baseline,
                earnings_growth_pct=100 * eps if eps is not None else None,
                spread_bps=quotes.get(symbol),
                earnings_days=days,
            )
        )
    if not rows or len(rows) < 0.9 * len(symbols):
        raise ValueError("Insufficient coverage or baseline history")
    return dict(
        day=day.isoformat(),
        asof=cutoff.isoformat(),
        benchmark=bars[benchmark][0],
        interval_ends=["09:05", "09:10", "09:15", "09:20", "09:25", "09:30"],
        rows=rows,
    )


def closing_prices(db, config, now):
    # Only the owner's explicitly configured list can consume scheduled daily calls.
    day = now.date().isoformat()
    symbols = config.get("closing_symbols")
    if (
        now.weekday() > 4
        or now.time() < dt.time(22, 30)
        or day in config.get("closed", [])
    ):
        raise ValueError("Outside the closing window")
    if (
        not sources.credential()
        or not isinstance(symbols, list)
        or not 1 <= len(symbols) <= 12
        or not all(
            isinstance(s, str) and re.fullmatch(r"[A-Z0-9-]{1,16}\.(?:PA|US)", s)
            for s in symbols
        )
    ):
        raise ValueError("Set credentials and 1 to 12 closing symbols")
    exe = Path(__file__).resolve().parents[2] / "target/release/chat-with-fundamentals"
    if not exe.is_file():
        raise ValueError("Build CWF first")
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS sq_closing(day TEXT PRIMARY KEY,started TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS ot_source_usage(at TEXT,service TEXT,cost REAL)"
        )
        if not db.execute(
            "INSERT OR IGNORE INTO sq_closing VALUES(?,?)", (day, now.isoformat())
        ).rowcount:
            raise ValueError("Already attempted this session")
    desk = SimpleNamespace(cmd=[str(exe), "--session", "desk"], db=db, demo=False)
    return refresh_prices(desk, dict(symbols=symbols, confirmed=True), provider=sources)


def run():
    p = argparse.ArgumentParser()
    p.add_argument(
        "--eodhd-live",
        action="store_true",
        help="Opt into European market data requests using your subscription",
    )
    p.add_argument("--job", choices=("opening", "closing"), default="opening")
    a = p.parse_args()
    if a.job == "closing" and not a.eodhd_live:
        p.error("Scheduled daily downloads require explicit --eodhd-live")
    os.umask(0o077)
    root = (
        Path(os.getenv("SLMAR_QUANT_HOME", Path.home() / ".local/share/slmar-quant"))
        / "research"
    )
    db = sqlite3.connect(
        (root / "desk.sqlite").resolve().as_uri() + "?mode=rw", uri=True, timeout=8
    )
    quant_tables(db)
    now = dt.datetime.now(PARIS)
    if a.job == "closing":
        result = closing_prices(db, json.loads((root / "paris.json").read_text()), now)
        print(
            f"Daily series refreshed: {len(result['updated'])}. Unavailable: {len(result['missing'])}."
        )
        if result["missing"]:
            sys.exit(1)
        return
    if db.execute(
        "SELECT 1 FROM sq_opening WHERE session='desk' AND day=?",
        (now.date().isoformat(),),
    ).fetchone():
        print("Opening already recorded.")
        return
    if a.eodhd_live:
        cfg = json.loads((root / "paris.json").read_text())
        key = os.getenv("SLMAR_QUANT_EODHD_KEY") or os.getenv("EODHD_API_KEY")
        event = collect(db, cfg, key, now)
        tmp = root / ("opening-" + os.urandom(8).hex() + ".tmp")
        with tmp.open("x") as f:
            json.dump(event, f, allow_nan=False)
        tmp.replace(root / "opening.json")
    print(
        "Opening recorded."
        if store_opening(db, "desk", root, dt.datetime.now(PARIS))
        else "No complete opening in the current window."
    )


if __name__ == "__main__":
    try:
        run()
    except Exception:
        sys.exit(
            "Job incomplete. Verify timing, previous attempts, coverage, volume baselines and private settings."
        )
