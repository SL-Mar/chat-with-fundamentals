"""One dated opening run. Reuses cron and a pre-existing, owner-only credential."""

import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import site
import stat
import sys
import time
from types import SimpleNamespace
import urllib.parse
from zoneinfo import ZoneInfo
from sources import fetch
from risk_feed import refresh_risk
from digest import BENCHMARK_NEWS, trading

UTC = dt.timezone.utc


def read_plan(folder, slot, now):
    if slot not in ("ny", "paris"):
        return None
    path = folder / "market-test.json"
    if not path.is_file():
        return None
    try:
        if (
            path.is_symlink()
            or path.stat().st_uid != os.getuid()
            or path.stat().st_mode & 0o077
        ):
            return None
        plan = json.loads(path.read_bytes())
        area = "us" if slot == "ny" else "fr"
        local = now.astimezone(
            ZoneInfo("America/New_York" if area == "us" else "Europe/Paris")
        )
        if (
            plan["date"] != local.date().isoformat()
            or not trading(area, local.date())
            or not (local.hour == 9 and 30 <= local.minute < 36)
            or plan["max_tickers"] not in (6, 10)
            or plan["quotes"] is not True
        ):
            return None
        return plan
    except (ValueError, TypeError, KeyError, OSError):
        return None


def read_token(plan):
    p = Path(plan["key_file"]).expanduser()
    with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW), "r") as f:
        props = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(props.st_mode)
            or props.st_uid != os.getuid()
            or props.st_mode & 0o077
        ):
            raise ValueError("Check file permissions")
        for line in f:
            match = re.fullmatch(
                r"""(?:export\s+)?(?:EODHD_API_TOKEN|EODHD_API_KEY|SLMAR_QUANT_EODHD_KEY)\s*=\s*['"]?([A-Za-z0-9._-]+)['"]?""",
                line.strip(),
            )
            if match and match[1] != "demo":
                return match[1]
    raise ValueError("No account credential")


def connect(area, key):
    # The cron interpreter uses -I. Load the installed quote client only on opt-in.
    import importlib

    try:
        websocket = importlib.import_module("websocket")
    except ModuleNotFoundError:
        sys.path.append(site.getusersitepackages())
        try:
            websocket = importlib.import_module("websocket")
        finally:
            sys.path.pop()
    route = "us" if area == "us" else "eu"
    url = (
        "wss://ws.eodhistoricaldata.com/ws/"
        + route
        + "-quote?"
        + urllib.parse.urlencode(dict(api_token=key))
    )
    return websocket.create_connection(url, timeout=6, redirect_limit=0)


def quotes(area, symbols, token, cutoff, clock, connection=connect):
    names = {s.removesuffix(".US") if area == "us" else s: s for s in symbols}
    result = {}
    sock = connection(area, token)
    try:
        if json.loads(sock.recv()).get("status_code") != 200:
            return result
        sock.send(json.dumps(dict(action="subscribe", symbols=",".join(names))))
        deadline = time.monotonic() + 25
        while len(result) < len(names) and time.monotonic() < deadline:
            sock.settimeout(max(0.05, deadline - time.monotonic()))
            try:
                payload = sock.recv()
            except Exception:
                break
            if not payload:
                break
            try:
                row = json.loads(payload)
                symbol = names.get(row.get("s"))
                if not symbol:
                    continue
                stamp = dt.datetime.fromtimestamp(row["t"] / 1000, UTC)
                bid, ask = float(row["bp"]), float(row["ap"])
                if (
                    not cutoff <= stamp <= clock()
                    or not 0 < bid < ask < 1e8
                    or not math.isfinite(bid + ask)
                    or (clock() - stamp).total_seconds() > 60
                ):
                    continue
                if symbol in result and result[symbol]["at"] >= stamp.isoformat():
                    continue
                result[symbol] = dict(
                    at=stamp.isoformat(),
                    bid=bid,
                    ask=ask,
                    spread=round(20000 * (ask - bid) / (ask + bid), 2),
                )
            except (
                TypeError,
                ValueError,
                AttributeError,
                KeyError,
                OverflowError,
                OSError,
            ):
                continue
        return result
    finally:
        sock.close()


def run_once(
    db,
    cards,
    plan,
    *,
    clock=lambda: dt.datetime.now(UTC),
    provider=None,
    connection=connect
):
    area = cards[0]["area"]
    today = plan["date"]
    local = clock().astimezone(
        ZoneInfo("America/New_York" if area == "us" else "Europe/Paris")
    )
    if (
        today != local.date().isoformat()
        or local.hour != 9
        or not 30 <= local.minute < 36
        or not trading(area, local.date())
        or plan["max_tickers"] not in (6, 10)
        or plan.get("quotes") is not True
        or any(
            c["area"] != area or c.get("sample") or c.get("sessionDay") != today
            for c in cards
        )
    ):
        raise ValueError("Outside approved window")
    cutoff = local.replace(hour=9, minute=30, second=0, microsecond=0).astimezone(UTC)
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS sq_session_checks(area TEXT, day TEXT, body TEXT, PRIMARY KEY(area,day))"
        )
        if not db.execute(
            "INSERT OR IGNORE INTO sq_session_checks VALUES(?,?,?)",
            (area, today, json.dumps(dict(error="Opening checks incomplete"))),
        ).rowcount:
            return
    result = dict(started=clock().isoformat(), checked=[], quotes={})
    try:
        if not provider:
            key = read_token(plan)
            provider = SimpleNamespace(credential=lambda: key, fetch=fetch)
        candidates = {}
        selected = []
        for c in cards:
            if c["side"] in candidates or len(c["picks"]) > 5:
                raise ValueError("Unexpected basket")
            candidates[c["side"]] = c["picks"]
        # Prioritize the basket that can pass the five-session benchmark gate.
        ordered = (
            ("short", "long")
            if (cards[0].get("benchmarkWeek") or 0) < 0
            else ("long", "short")
        )
        selected = [p for side in ordered for p in candidates.get(side, [])][
            : plan["max_tickers"]
        ]
        stocks = [p["symbol"] for rows in candidates.values() for p in rows]
        if not 1 <= len(stocks) <= 10 or len(set(stocks)) != len(stocks):
            raise ValueError("Invalid symbols")
        proxy = BENCHMARK_NEWS[area]
        batch = dict(cards[0], picks=selected)
        refresh_risk(
            db,
            batch,
            confirmed=True,
            scheduled=True,
            provider=provider,
            batch=True,
            clock=clock,
        )
        result["checked"] = [p["symbol"] for p in selected]
        with db:
            db.execute(
                "INSERT INTO ot_source_usage(at,service,cost) VALUES(?,?,null)",
                (clock().isoformat(), "EODHD " + area + " quote connection attempt"),
            )
        result["quotes"] = quotes(
            area, [proxy] + stocks, provider.credential(), cutoff, clock, connection
        )
    except Exception:
        # Never log exception strings containing transport URLs or credentials.
        result["error"] = "Opening checks incomplete"
    result["finished"] = clock().isoformat()
    with db:
        db.execute(
            "UPDATE sq_session_checks SET body=? WHERE area=? AND day=?",
            (json.dumps(result, allow_nan=False), area, today),
        )
