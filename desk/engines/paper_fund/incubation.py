"""One private shadow book per admitted rule set. No writes to the fund ledger or journal."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import sqlite3
import statistics
import subprocess
import sys
import tempfile
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from . import committee, mandates, market, sessions
from .desk import compliance
from .desk.compliance import digest
from .journal import Journal, JournalError, writer
from .lake import Lake

ENGINE = Path(__file__).with_name("forward.cjs")
SCHEMA = """
CREATE TABLE IF NOT EXISTS history(
    candidate TEXT, day TEXT, payload TEXT NOT NULL, seal TEXT NOT NULL,
    PRIMARY KEY(candidate, day));
CREATE TABLE IF NOT EXISTS heads(candidate TEXT PRIMARY KEY, seal TEXT NOT NULL);
"""
ERRORS = (OSError, sqlite3.Error, ValueError, JournalError, KeyError, TypeError, IndexError,
          AttributeError, ArithmeticError, subprocess.SubprocessError)


def fingerprint():
    return hashlib.sha256(ENGINE.read_bytes()).hexdigest()


def engine(**request):
    try:
        job = subprocess.run(["node", str(ENGINE)], input=json.dumps(request, allow_nan=False),
                             text=True, capture_output=True, timeout=90, env={"PATH": os.environ["PATH"]})
    except FileNotFoundError as exc:
        raise ValueError("Install Node.js 22 to run paper incubation") from exc
    if job.returncode:
        raise ValueError("Incubation engine refused the request. " + job.stderr[:200])
    return json.loads(job.stdout)


def admission(fund, review, memo):
    manifest = json.loads((review / "manifest.json").read_text())
    reference = "fixed" if manifest["reference"] == "Fixed low beta and momentum" else ""
    journal = Journal(review / "reference" / "journal.jsonl")
    journal.verify()
    with closing(Lake(review / "lake.sqlite", readonly=True)) as lake:
        packet = committee.snapshot(replace(fund, allocation=reference), lake, journal.entries())
    if manifest["id"] != packet["id"]:
        raise ValueError("Original committee inputs changed")
    if memo.stat().st_size > 64_000_000:
        raise ValueError("Decision file is too large")
    result = engine(market=packet, memo=json.loads(memo.read_text()))
    return dict(result, config=fund.digest, benchmark=fund.benchmark, currency=fund.market.currency,
                capital=fund.capital, brake=fund.limits.drawdown_half, version="forward-1", engine=fingerprint())


def _frame(fund, lake, day, extra):
    dates = market.sessions(lake, day, committee.WARM + 1)
    if (len(dates) != committee.WARM + 1 or dates[-1] != day or
            any(sessions.following(fund.market.key, a) != b for a, b in zip(dates, dates[1:]))):
        raise ValueError("Incomplete incubation calendar")
    index = market.proxy_curve(lake, fund.benchmark, dates)
    ranks = lake.universe(day[:7])
    if len(index) != len(dates) or not ranks:
        raise ValueError("Missing benchmark or monthly universe")
    names = sorted((set(ranks) | extra) - fund.restricted - {fund.benchmark})
    return dict(dates=dates, index=list(index.values()), members={day[:7]: ranks},
                assets=committee.instruments_for(lake, names, dates), capital=fund.capital,
                minimum=fund.universe.min_price, top=fund.universe.top,
                limits=dict(fund.limits.values), costs=dict(fund.costs.values))


def _reference(fund, state, journal, sealed, lake):
    day = sealed["cycle"]
    compliance.validate_seal(fund, journal, sealed, True)
    if journal.last("orders.frozen") != sealed or sealed["body"]["policy"]["config"] != fund.digest:
        raise ValueError("Use the latest matching primary paper book")
    uri = (state / "ledger.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as ledger:
        if ledger.execute("SELECT date,digest FROM seals ORDER BY date DESC LIMIT 1").fetchone() != (day, sealed["hash"]):
            raise ValueError("Unpinned fund session")
    event = journal.find(day, "data.event")[-1]["body"]
    if (event["backfill"] or event["snapshots"]["normalized"] != lake.day_digest(day)
            or lake.db.execute("SELECT max(date) FROM sessions").fetchone()[0] != day):
        raise ValueError("Only a current, unchanged close is eligible")
    nav = journal.find(day, "acct.nav")[-1]["body"]["exact"][0]
    if not math.isfinite(nav) or nav <= 0:
        raise ValueError("Invalid fund value")
    return nav, set(event.get("rejected_codes", ()))


def _history(db):
    accounts = {}
    for key, day, raw, seal in db.execute("SELECT * FROM history ORDER BY candidate,day"):
        rows = accounts.setdefault(key, [])
        row = json.loads(raw)
        if (row["key"] != key or row["day"] != day or row["prev"] != (rows[-1]["seal"] if rows else "")
                or seal != digest(row) or row["book"]["step"] != len(rows)):
            raise ValueError("Incubation history changed. Preserve the file for inspection.")
        rows.append(dict(row, seal=seal))
    if dict(db.execute("SELECT candidate,seal FROM heads")) != {k: v[-1]["seal"] for k, v in accounts.items()}:
        raise ValueError("Incubation history does not match the stored heads")
    return accounts


def _append(db, fund, journal, sealed, info, key, rows, frame, reference):
    day = sealed["cycle"]
    prior = rows[-1] if rows else None
    if info["config"] != fund.digest or info["through"] > day or info["version"] != "forward-1":
        raise ValueError("Candidate configuration or observation period differs")
    if info["engine"] != fingerprint():
        raise ValueError("Incubation engine changed. Keep the enrolled version.")
    if prior and sessions.following(fund.market.key, prior["day"]) != day:
        raise ValueError("Missing close after " + prior["day"] + ". Cannot backdate a paper plan.")
    book = engine(market=frame, rules=info["rules"], prior=prior["book"] if prior else None)
    if book["state"]["stale"]:
        raise ValueError("Unreliable mark. Inspect the candidate before continuing.")
    index = frame["index"]
    row = dict(day=day, key=key, fundBrake=journal.find(day, "risk.decision")[-1]["body"]["brake"], prev=prior["seal"] if prior else "", fund=sealed["hash"], reference=reference,
               proxy=prior["proxy"] * index[-1] / index[-2] if prior else 1.0, book=book, inputs=digest(frame))
    if sealed["body"]["policy"].get("primary_mandates"):
        row["primary"] = True
    if not prior:
        row["admission"] = info
    stamp = journal.clock()
    if not sessions.timely(fund.market.key, day, stamp) or stamp < dt.datetime.fromisoformat(sealed["at"]):
        raise ValueError("Incubation must freeze after the primary close and before the next open")
    row["at"] = stamp.isoformat()
    seal = digest(row)
    with db:
        db.execute("INSERT INTO history VALUES(?,?,?,?)", (key, day, json.dumps(row, allow_nan=False), seal))
        db.execute("INSERT OR REPLACE INTO heads VALUES(?,?)", (key, seal))
    rows.append(dict(row, seal=seal))


def evaluate(info, rows):
    """Provisional review criteria. Eligibility can fall away and never changes fund weights."""
    books = [r["book"] for r in rows]
    state = books[-1]["state"]
    closed = sum(f["side"] == "Sell" for b in books for f in b["fills"])
    dates = sum(any(f["side"] == "Buy" for f in b["fills"]) for b in books)
    nav = [b["state"]["nav"] / info["capital"] for b in books]
    ref = [r["reference"] / rows[0]["reference"] for r in rows]
    blend = [.9 * a + .1 * b for a, b in zip(ref, nav)]

    def drawdown(curve):
        worst, peak = 0., 1.
        for value in curve:
            peak = max(peak, value)
            worst = max(worst, 1 - value / peak)
        return worst

    def returns(curve):
        return [b / a - 1 for a, b in zip(curve, curve[1:])]

    try:
        corr = statistics.correlation(returns(nav), returns(ref))
    except statistics.StatisticsError:
        corr = None
    dd, extra = drawdown(nav), drawdown(blend) - drawdown(ref)
    checks = [
        ("Observed returns", len(rows) - 1, "≥ 60", len(rows) > 60),
        ("Completed trades", closed, "≥ 10", closed >= 10),
        ("Entry dates", dates, "≥ 5", dates >= 5),
        ("Net return", f"{nav[-1]-1:+.2%}", f"> {max(0.,rows[-1]['proxy']-1):.2%}",
         nav[-1] > max(1., rows[-1]["proxy"])),
        ("Maximum drawdown", f"{dd:.2%}", f"< {info['brake']:.2%}", dd < info["brake"]),
        ("Fund correlation", "Pending" if corr is None else f"{corr:.3f}", "< 0.85", corr is not None and corr < .85),
        ("Extra drawdown at 10% weight", f"{extra:+.2%}", "≤ 0.50%", extra <= .005),
    ]
    status = ("Risk stop" if state["halted"] else "Risk review" if state["braked"] else
              "Eligible for review" if all(c[-1] for c in checks) else
              "Observing" if len(rows) <= 60 else "Criteria unmet")
    return dict(status=status, checks=checks)


def render(state, accounts, issues, *, exercise=False, views=None):
    if views is None:
        views = mandates.board(accounts, {}, evaluate)
    items = []
    for key, rows in accounts.items():
        if not rows:
            continue
        info = rows[0]["admission"]
        items.append(dict(key=key, info=info, rows=rows, issue=issues.get(key, ""), **views[key]))
    payload = json.dumps(dict(exercise=exercise, items=items, free=mandates.available(views),
                              policy=mandates.POLICY, paused=bool(issues)), allow_nan=False).replace("<", "\\u003c")
    text = Path(__file__).with_name("incubation.html").read_text().replace("__WATCH__", payload)
    path = state / "incubation.html"
    with tempfile.NamedTemporaryFile(mode="w", dir=state, delete=False) as out:
        out.write(text)
    os.replace(out.name, path)
    return path


def refresh(fund, state, journal, sealed, new=None, decision=None):
    if not sealed:
        raise ValueError("First run the primary paper cycle for a current close")
    day = sealed["cycle"]
    with closing(Lake(state / "lake.sqlite", readonly=True)) as lake:
        reference, rejected = _reference(fund, state, journal, sealed, lake)
        with closing(sqlite3.connect(state / "incubation.sqlite")) as db:
            db.executescript(SCHEMA + mandates.SCHEMA)
            accounts = _history(db)
            votes = mandates.decisions(db, accounts)
            pins = {e["cycle"]: e["hash"] for e in journal.entries() if e["kind"] == "orders.frozen"}
            if any(pins.get(r["day"]) != r["fund"] for rows in accounts.values() for r in rows):
                raise ValueError("Incubation history does not match the primary journal")
            if new:
                key = digest([fund.digest, new["rules"]])
                if key in accounts:
                    raise ValueError("These rules are already enrolled. The observation clock cannot be reset.")
                accounts[key] = []
            issues = {}
            for key, rows in accounts.items():
                if mandates.retired(votes.get(key, {})):
                    continue
                try:
                    extra = set()
                    if rows:
                        last = rows[-1]
                        if last["day"] == day and last["fund"] == sealed["hash"]:
                            continue
                        prior = last["book"]
                        extra.update(h["code"] for h in prior["state"]["holdings"] + prior["pending"]["buys"])
                    if extra & rejected:
                        raise ValueError("Invalid market record for a candidate holding or order")
                    info = rows[0]["admission"] if rows else new
                    frame = _frame(fund, lake, day, extra)
                    _append(db, fund, journal, sealed, info, key, rows, frame, reference)
                except ERRORS as exc:
                    issues[key] = str(exc)
            if any(accounts.values()):
                views = mandates.board(accounts, votes, evaluate)
                if decision and not issues:
                    mandates.decide(db, fund, journal, day, accounts, views, *decision)
                    views = mandates.board(accounts, mandates.decisions(db, accounts), evaluate)
                path = render(state, accounts, issues, views=views)
            elif not issues:
                raise ValueError("No enrolled candidates")
            if issues:
                raise ValueError("Incubation paused. " + " ".join(issues.values()))
            return path


def after_close(fund, state, journal, sealed):
    try:
        refresh(fund, state, journal, sealed)
    except ERRORS as exc:
        print(f"Paper fund sealed. Check incubation separately: {exc}", file=sys.stderr)


def run(fund, state, review=None, memo=None, *, decision=None):
    if bool(review) != bool(memo):
        raise ValueError("Supply both --review and --memo for admission")
    try:
        if not memo and not (state / "incubation.sqlite").is_file():
            raise ValueError("No incubation accounts. Supply a committee review and memo.")
        new = admission(fund, review, memo) if memo else None
        with writer(state):
            journal = Journal(state / "journal.jsonl")
            journal.verify()
            return refresh(fund, state, journal, journal.last("orders.frozen"), new, decision)
    except ERRORS as exc:
        raise ValueError(f"Cannot update incubation. {exc}") from exc
