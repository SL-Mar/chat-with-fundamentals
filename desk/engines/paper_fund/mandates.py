"""Committee recommendations and local owner decisions for a separate, capped paper model."""
from __future__ import annotations

import datetime as dt
import json

from . import sessions
from .desk.compliance import digest

# Portfolio weights in basis points. The trial budget does not modify the primary book.
POLICY = "mandate-1"
FULL, HALF, BUDGET = 500, 250, 1000
WINDOW, LAG = 20, .01
SCHEMA = """
CREATE TABLE IF NOT EXISTS mandates(
    seq INTEGER PRIMARY KEY, candidate TEXT, day TEXT, payload TEXT NOT NULL, seal TEXT NOT NULL,
    UNIQUE(candidate,day));
CREATE TABLE IF NOT EXISTS mandate_head(id INTEGER PRIMARY KEY CHECK(id=1), seal TEXT NOT NULL);
"""


def decisions(db, accounts):
    """Check the sequence, candidate evidence and pinned journal head before applying any vote."""
    found, prev = {}, ""
    by_seal = {r["seal"]: (key, r["day"]) for key, rows in accounts.items() for r in rows}
    for seq, key, day, raw, seal in db.execute("SELECT * FROM mandates ORDER BY seq"):
        vote = json.loads(raw)
        if (vote["seq"] != seq or vote["prev"] != prev or digest(vote) != seal
                or by_seal.get(vote["evidence"]) != (key, day) or vote["policy"] != POLICY
                or vote["choice"] not in ("approve", "decline")):
            raise ValueError("Invalid owner decision history")
        found.setdefault(key, {})[day] = dict(vote, seal=seal)
        prev = seal
    if db.execute("SELECT seal FROM mandate_head").fetchall() != ([(prev,)] if prev else []):
        raise ValueError("Missing or changed owner decision")
    return found


def _excess(rows, end):
    if end < WINDOW:
        return None
    start, stop = rows[end - WINDOW], rows[end]
    relative = stop["book"]["state"]["nav"] / start["book"]["state"]["nav"] - stop["proxy"] / start["proxy"]
    return round(relative * 100, 8)  # percentage points


def _recommend(i, review, state, brake, weight, since, changed, recent, earlier):
    if state["halted"]:
        return "Retire", 0, "The candidate hit its full drawdown stop. Its effective weight is already zero."
    if weight:
        if i - since >= 2 * WINDOW and max(recent, earlier) <= -100 * LAG:
            return "Retire", 0, ("The strategy trailed its proxy in two separate 20-session periods "
                                 f"since promotion ({earlier:+.2f} and {recent:+.2f} pp).")
        if state["braked"] or brake != "none":
            return "Suspend", 0, "A drawdown brake is active. The trial model has moved this weight to cash."
        if i - since >= WINDOW and recent <= -100 * LAG and weight == FULL:
            return "Reduce", HALF, f"The last 20 sessions trailed the benchmark by {-recent:.2f} pp. Halve the mandate."
        if weight == HALF and i - changed >= WINDOW and recent >= 0 and review["status"] == "Eligible for review":
            return "Restore", FULL, "Twenty sessions since the cut, the strategy matches or beats its proxy and passes all checks."
        if review["status"] != "Eligible for review" and weight == FULL:
            return "Reduce", HALF, "The strategy no longer passes every eligibility check. Reduce exposure while monitoring."
        return "Maintain", weight, "Keep the approved weight. No change threshold has been reached."
    if brake != "none" or state["braked"]:
        return "Observe", 0, "Risk controls prevent promotion while a drawdown brake is active."
    if review["status"] == "Eligible for review" and recent >= 0:
        return "Promote", FULL, "All seven checks pass and the latest 20 sessions kept pace with the proxy."
    if i < 60:
        return "Observe", 0, f"Collect {60-i} more forward returns before considering promotion."
    return "Observe", 0, "Promotion needs seven passing checks and a non-negative 20-session return spread."


def timeline(rows, reviews, votes):
    """Replay the mandate as of each close. Only yesterday's effective weight earns today's return."""
    history = []
    weight = active = since = changed = 0
    retired = False
    contribution = 0.
    for i, (row, review) in enumerate(zip(rows, reviews, strict=True)):
        if retired:
            raise ValueError("A retired candidate received a later observation")
        state = row["book"]["state"]
        if active:
            contribution += active * (state["nav"] / rows[i-1]["book"]["state"]["nav"] - 1)
        recent, earlier = _excess(rows, i), _excess(rows, i - WINDOW)
        brake = row.get("fundBrake", "unknown")
        action, target, reason = _recommend(i, review, state, brake, weight, since, changed, recent, earlier)
        ticket = digest([POLICY, row["seal"], action, weight, target]) if action not in ("Observe", "Maintain") else ""
        vote = votes.get(row["day"])
        if vote and (not ticket or vote["ticket"] != ticket):
            raise ValueError("Recorded decision differs from the original recommendation")
        before = weight
        if vote and vote["choice"] == "approve":
            weight, changed = target, i
            if action == "Promote":
                since = i
            retired = action == "Retire"
        used = active
        active = 0 if state["halted"] or state["braked"] or brake != "none" else weight
        history.append(dict(action=action, reason=reason, before=before, target=target, approved=weight,
                            active=active, used=used, contribution=contribution, recent=recent, earlier=earlier,
                            ticket=ticket, vote=vote, retired=retired))
    return history


def board(accounts, votes, evaluate):
    views = {}
    for key, rows in accounts.items():
        if not rows:
            continue
        info = rows[0]["admission"]
        assessments = [evaluate(info, rows[:i+1]) for i in range(len(rows))]
        steps = timeline(rows, assessments, votes.get(key, {}))
        views[key] = dict(assessments=assessments, steps=steps)
    return views


def available(views):
    return BUDGET - sum(view["steps"][-1]["approved"] for view in views.values())


def decide(db, fund, journal, day, accounts, views, ticket, choice, note, primary=False):
    """Called under the primary writer lock after verifying every account and the fund's last close."""
    if choice not in ("approve", "decline") or not note.strip() or len(note) > 500:
        raise ValueError("Give an owner decision and a reason of 1 to 500 characters")
    matches = [(key, v["steps"][-1]) for key, v in views.items() if ticket and ticket == v["steps"][-1]["ticket"]]
    if len(matches) != 1:
        raise ValueError("Unknown or expired recommendation. Open the latest dashboard.")
    key, step = matches[0]
    row = accounts[key][-1]
    if row["day"] != day or step["vote"] or step["retired"]:
        raise ValueError("This recommendation expired or was already decided")
    if bool(row.get("primary")) != primary:
        raise ValueError("Use --primary only for a mandate decision in an integrated primary paper book")
    stamp = journal.clock()
    if not sessions.timely(fund.market.key, day, stamp) or stamp < dt.datetime.fromisoformat(row["at"]):
        raise ValueError("Owner decisions must follow this close and precede the next open")
    if choice == "approve" and step["target"] - step["before"] > available(views):
        raise ValueError("The paper budget cannot exceed 10% across all approved candidates")
    last = db.execute("SELECT seq,seal FROM mandates ORDER BY seq DESC LIMIT 1").fetchone() or (0, "")
    vote = dict(seq=last[0]+1, prev=last[1], evidence=row["seal"], ticket=ticket, policy=POLICY,
                at=stamp.isoformat(), primary=primary, choice=choice, note=note.strip(), action=step["action"],
                before=step["before"], target=step["target"])
    seal = digest(vote)
    with db:
        db.execute("INSERT INTO mandates VALUES(?,?,?,?,?)", (vote["seq"], key, day, json.dumps(vote), seal))
        db.execute("INSERT OR REPLACE INTO mandate_head VALUES(1,?)", (seal,))


def retired(votes):
    return any(v["choice"] == "approve" and v["action"] == "Retire" for v in votes.values())
