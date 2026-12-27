"""Verify the frozen book before mutation and deliver the SQLite settlement exactly once."""
from __future__ import annotations

import datetime as dt

from .. import market, sessions
from ..journal import JournalError
from . import accounting, compliance


def check_head(fund, journal, ledger, live):
    journal.verify(incremental=not live)
    sealed = journal.last("orders.frozen")
    stored = ledger.db.execute("SELECT date,digest FROM seals ORDER BY date DESC LIMIT 1").fetchone()
    if stored:
        pinned = journal.find(stored[0], "orders.frozen")
        if len(pinned) != 1 or pinned[0]["hash"] != stored[1]:
            raise JournalError("journal does not match the ledger's sealed head")
    if sealed:
        compliance.validate_seal(fund, journal, sealed, live)
        if not stored or stored[0] != sealed["cycle"]:
            # Includes a restart after appending the freeze but before saving the independent pin.
            ledger.seal(sealed["cycle"], sealed["hash"])
    return sealed


def post(fund, lake, journal, ledger, raw, date, data, frozen, live, say):
    navs = ledger.navs()
    latest = navs[-1][0] if navs else None
    if latest and latest > date:
        raise accounting.AccountingStop("cannot settle out of order")
    if live:
        if data["kind"] != "data.event" or data["body"]["backfill"]:
            raise accounting.AccountingStop("backfilled data cannot produce a live decision")
        if not compliance._snapshot_intact(raw, data):
            raise accounting.AccountingStop("archived vendor file unchanged check failed")
        if lake.day_digest(date) != data["body"]["snapshots"].get("normalized"):
            raise accounting.AccountingStop("normalized session differs from intake")
        if not sessions.trading(fund.market.key, dt.date.fromisoformat(date)):
            raise accounting.AccountingStop("market holiday")
        stamp = dt.datetime.fromisoformat(data["at"])
        if stamp.tzinfo is None or stamp < sessions.window(fund.market.key, date)[0]:
            raise accounting.AccountingStop("input predates the session close")

    previous = next((d for d, _ in reversed(navs) if d < date), None)
    if previous:
        stored = market.sessions(lake, date, 2)
        if (stored != [previous, date] or (live and sessions.following(fund.market.key, previous) != date)):
            raise accounting.AccountingStop(f"session gap after {previous}, settle missing sessions in order")
        if not journal.find(previous, "acct.nav"):
            raise accounting.AccountingStop(f"recover the interrupted settlement on {previous} first")
    if live and not previous and not sessions.timely(fund.market.key, date, journal.clock()):
        raise accounting.AccountingStop("outside the live order window")
    if frozen and not previous:
        raise accounting.AccountingStop("missing prior ledger for frozen book")

    due = frozen if frozen and frozen["cycle"] == previous else None
    if frozen and frozen["cycle"] > (previous or ""):
        raise accounting.AccountingStop("order date does not match ledger")
    orders = due["body"]["orders"] if due else {}
    if set(data["body"].get("rejected_codes", ())) & (set(orders) | ledger.positions().keys()):
        raise accounting.AccountingStop("invalid market record for an order or holding")
    overnight = None
    if live and previous:
        stored, series, rate = data["body"]["overnight"]
        # A missed session may have been restored after intake. Preserve the then-known rate.
        if (stored and stored > previous) or series != fund.overlay.short_yield:
            raise accounting.AccountingStop("prior rate basis does not match the book")
        overnight = rate or 0.0
    ranks = lake.universe(date[:7]) if due else {}
    source = compliance.digest([data["hash"], due["hash"] if due else "", fund.digest, ranks])
    fills, nav = accounting.settle(fund, lake, ledger, date, orders, source=source, overnight=overnight)
    payload = {**fills, "orders_from": due["id"] if due else ""}
    seen = journal.find(date, "exec.fill")
    if seen and (len(seen) != 1 or seen[0]["body"] != payload):
        raise JournalError("settlement disagrees with journal fills")
    filled = seen[0] if seen else say("execution", "exec.fill", payload, [data, due] if due else [data])
    values = journal.find(date, "acct.nav")
    if values and (len(values) != 1 or values[0]["body"] != nav):
        raise JournalError("settlement disagrees with journal NAV")
    return values[0] if values else say("accountant", "acct.nav", nav, [filled])
