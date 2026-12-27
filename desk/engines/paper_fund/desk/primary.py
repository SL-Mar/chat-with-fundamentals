"""Approved strategies inside the primary paper portfolio. All targets still go through PM and Risk."""
from __future__ import annotations

import datetime as dt
import math
import sqlite3
from contextlib import closing

from .. import incubation, mandates, sessions
from . import compliance

ERRORS = incubation.ERRORS


def targets(book, frame, budget):
    """Current close holdings, less planned exits, plus next-open entries. Leave idle cash idle."""
    state, pending = book["state"], book["pending"]
    if not budget or state["braked"] or state["halted"]:
        return {}
    if state["stale"] or state["nav"] <= 0 or pending["signal"] != frame["dates"][-1]:
        raise ValueError("Invalid mandate mark or plan")
    exits = dict(pending["sells"])
    values = {h["code"]: h["shares"] * h["mark"] for h in state["holdings"] if h["code"] not in exits}
    prices = {a["code"]: a["bars"][-1][2] for a in frame["assets"] if a["bars"][-1]}
    for order in pending["buys"]:
        code = order["code"]
        if code in values or order["qty"] <= 0:
            raise ValueError("Invalid entry in mandate plan")
        values[code] = prices[code] * order["qty"]
    if any(v < 0 or not math.isfinite(v) for v in values.values()):
        raise ValueError("Invalid mandate exposure")
    denominator = max(state["nav"], sum(values.values()))
    return {c: w for c, v in sorted(values.items()) if (w := math.floor(budget*v/denominator*1e6)/1e6)}


def _authorised(fund, journal, path, date):
    """Use only the last owner decision bound to this exact series of primary freezes."""
    prior = journal.last("orders.frozen")
    last_mix = next((e["body"] for e in reversed(journal.entries())
                     if e["kind"] == "mandates.applied" and prior and e["cycle"] == prior["cycle"]), {})
    pinned = last_mix.get("ownerHead", "")
    if not path.is_file():
        if pinned:
            raise ValueError("Primary owner record is missing")
        return {}, "", []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        accounts = incubation._history(db)
        votes = mandates.decisions(db, accounts)
    ordered = sorted((v for by_day in votes.values() for v in by_day.values()), key=lambda v: v["seq"])
    if pinned and not any(v["seal"] == pinned for v in ordered):
        raise ValueError("Primary owner record was replaced")
    if not ordered:
        return {}, "", []
    pins = {e["cycle"]: e["hash"] for e in journal.entries() if e["kind"] == "orders.frozen"}
    ready = {}
    for key, records in votes.items():
        rows = accounts[key]
        info = rows[0]["admission"]
        if (info["config"] != fund.digest or key != compliance.digest([fund.digest, info["rules"]])
                or any(pins.get(r["day"]) != r["fund"] or r["day"] >= date for r in rows)):
            raise ValueError("Candidate belongs to another book or close")
        for r in rows:
            vote = records.get(r["day"])
            if not vote:
                continue
            stamp = dt.datetime.fromisoformat(vote["at"])
            if (not vote.get("primary") or not r.get("primary") or stamp < dt.datetime.fromisoformat(r["at"])
                    or not sessions.timely(fund.market.key, r["day"], stamp)):
                raise ValueError("Unconfirmed primary mandate or late vote")
        view = mandates.board({key: rows}, votes, incubation.evaluate)[key]["steps"][-1]
        if view["approved"]:
            latest = next(v for v in reversed(list(records.values())) if v["choice"] == "approve")
            if latest["target"] != view["approved"] or not 0 < view["approved"] <= mandates.FULL:
                raise ValueError("Unauthorised weight")
            ready[key] = (rows[-1], info, view, latest)
    if sum(v["approved"] for _, _, v, _ in ready.values()) > mandates.BUDGET:
        raise ValueError("Mandate cap exceeded")
    changes = []
    original = next((v["seq"] for v in ordered if v["seal"] == pinned), 0)
    for key, records in votes.items():
        for day, vote in records.items():
            if vote["seq"] > original:
                changes.append(dict(key=key, day=day, at=vote["at"], action=vote["action"], choice=vote["choice"],
                                    before=vote["before"], target=vote["target"], seal=vote["seal"]))
    return ready, ordered[-1]["seal"], changes


def plan(fund, lake, journal, date, capacity, brake):
    """The sleeve can use only momentum capital. A risk brake overrides every mandate."""
    ready, head, changes = _authorised(fund, journal, journal.path.parent / "incubation.sqlite", date)
    total = sum(v["active"] for _, _, v, _ in ready.values()) / 10000
    fraction = min(1., capacity / total) if total and brake == "none" else 0.
    sleeves = {}
    rejected = set(journal.find(date, "data.event")[-1]["body"].get("rejected_codes", ()))
    for key, (last, info, view, vote) in ready.items():
        weight = view["active"] / 10000 * fraction
        status, names, signal = "Active", {}, ""
        try:
            if not weight:
                status = "Risk or budget hold"
            elif sessions.following(fund.market.key, last["day"]) != date:
                status, weight = "Stale close", 0.
            else:
                if info["engine"] != incubation.fingerprint():
                    raise ValueError("Changed incubation engine")
                prior = last["book"]
                extra = {h["code"] for h in prior["state"]["holdings"] + prior["pending"]["buys"]}
                if rejected & extra:
                    raise ValueError("Invalid market record")
                frame = incubation._frame(fund, lake, date, extra)
                book = incubation.engine(market=frame, rules=info["rules"], prior=prior)
                if book["state"]["halted"] or book["state"]["braked"]:
                    status, weight = "Candidate risk hold", 0.
                names = targets(book, frame, weight)
                signal = compliance.digest(book)
        except incubation.ERRORS:
            status, weight = "Unverified signal", 0.
        sleeves[key] = dict(approved=view["approved"]/10000, budget=weight, targets=names, status=status,
                            vote=vote["seal"], action=vote["action"], voted=vote["at"], evidence=last["seal"],
                            signal=signal, idea=info["idea"])
    return dict(capacity=capacity, allocated=sum(s["budget"] for s in sleeves.values()), brake=brake,
                sleeves=sleeves, ownerHead=head, changes=changes)


def focus(mix):
    return {c for sleeve in mix.get("sleeves", {}).values() for c in sleeve["targets"]}
