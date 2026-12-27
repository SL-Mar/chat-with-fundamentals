"""Scheduled, dated desk observations and personal decisions. No model or order transport."""

import datetime as dt
import json
import os
import sqlite3
import re
from pathlib import Path
from zoneinfo import ZoneInfo
from contextlib import closing

DESK_NAMES = {"fr": "FR Market", "us": "US Market", "shipping": "Shipping"}
ZONE_PARIS = ZoneInfo("Europe/Paris")
ZONE_NY = ZoneInfo("America/New_York")


# The installed executable embeds the same session calendar as the paper engine.
if "trading" not in globals():
    import runpy
    from markets import regular_session, last_complete_day

    trading = runpy.run_path(
        str(Path(__file__).resolve().parents[1] / "engines/paper_fund/sessions.py")
    )["trading"]

# Decision days from the published calendars. Review tentative dates before extending.
# https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
# https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html
POLICY_DAYS = {
    "Fed": "2026-01-28 2026-03-18 2026-04-29 2026-06-17 2026-07-29 2026-09-16 2026-10-28 2026-12-09 2027-01-27 2027-03-17 2027-04-28 2027-06-09 2027-07-28 2027-09-15".split(),
    "ECB": "2026-02-05 2026-03-19 2026-04-30 2026-06-11 2026-07-23 2026-09-10 2026-10-29 2026-12-17 2027-02-04 2027-03-18 2027-04-29 2027-06-10 2027-07-22 2027-09-09".split(),
}


def policy_window(area, start):
    """Cover the issue session through its fifth close, including intervening holidays."""
    stop = start
    flags = []
    try:
        if not trading(area, start):
            flags.append("Market closed")
        pending = 5
        while True:
            if trading(area, stop):
                pending -= 1
                if not pending:
                    break
            stop += dt.timedelta(days=1)
    except ValueError:
        return None, ["Unverified exchange calendar"]
    if start < dt.date(2026, 1, 1) or stop > dt.date(2027, 9, 30):
        flags.append("Unverified policy calendar · update decision dates")
    for bank in (("Fed", "ECB") if area == "fr" else ("Fed",)):
        for stamp in POLICY_DAYS[bank]:
            if start.isoformat() <= stamp <= stop.isoformat():
                flags.append(f"{bank} decision on {stamp}")
    return stop, flags


def digest_tables(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS sq_hidden(session TEXT,ref TEXT,at TEXT,PRIMARY KEY(session,ref))"
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS sq_outcomes(
        ref TEXT PRIMARY KEY, area TEXT, issued TEXT, decision TEXT, outcome TEXT, body TEXT)"""
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS sq_digests(id TEXT PRIMARY KEY,at TEXT,body TEXT)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS sq_insights(ref TEXT PRIMARY KEY,area TEXT,body TEXT)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS sq_actions(session TEXT,ref TEXT,at TEXT,action TEXT,rating TEXT,note TEXT,PRIMARY KEY(session,ref))"
    )


def active_evaluation(root):
    # The single pointer switches both books together. Older folders stay readable.
    path = root / "desks" / "evaluation.json"
    if not path.exists():
        return {}
    period = json.loads(path.read_bytes())
    if dt.date.fromisoformat(period["id"]).isoformat() != period["id"]:
        raise ValueError("Invalid evaluation date")
    return period


def desk_dir(root, name, period):
    base = root / "desks"
    return base / period["id"] if period and name in ("us", "fr") else base


def read_desk(folder, name):
    f = folder / (name + ".json")
    if name not in DESK_NAMES or f.is_symlink() or f.stat().st_size > 24_000_000:
        raise ValueError("Invalid local board")
    return json.loads(f.read_bytes())


# The rule and its dated observation window are fixed at issue. A subsequent
# collector refresh can settle a test once, never change the proposed rule.
def weekly_readings(brief):
    import math

    metrics = {}
    for m in brief.get("metrics", []):
        try:
            if (
                m["label"]
                not in ("Gibraltar Strait", "Dover Strait", "US distillate exports")
                or (
                    dt.date.fromisoformat(m["end"]) - dt.date.fromisoformat(m["base"])
                ).days
                != 7
                or not all(
                    type(m[k]) in (float, int) and math.isfinite(m[k])
                    for k in ("change", "value")
                )
                or m["value"] < 0
                or m["value"] - m["change"] < 0
            ):
                continue
            metrics[m["label"]] = {
                k: m[k]
                for k in ("label", "value", "change", "source", "unit", "end", "base")
            }
        except (KeyError, TypeError, ValueError):
            continue
    return metrics


def propose_shipping(brief, now):
    metrics = weekly_readings(brief)
    today = now.date()
    for names in (["Gibraltar Strait", "Dover Strait"], ["US distillate exports"]):
        if not all(name in metrics for name in names):
            continue
        rows = [metrics[name] for name in names]
        end = dt.date.fromisoformat(rows[0]["end"])
        if not 0 <= (today - end).days <= 10 or not all(
            m["end"] == end.isoformat() and m["change"] for m in rows
        ):
            continue
        # The target week starts after publication, even for delayed weekly series.
        base = today + dt.timedelta(days=(end.weekday() - today.weekday()) % 7)
        target = base + dt.timedelta(days=7)
        directions = ["rise" if m["change"] > 0 else "fall" for m in rows]
        if len(rows) == 1:
            idea = "US distillate exports will " + directions[0] + " again."
            test = "US distillate exports"
        else:
            idea = (
                "Tanker traffic will "
                + directions[0]
                + " again at Gibraltar and Dover."
                if directions[0] == directions[1]
                else "Tanker traffic will "
                + directions[0]
                + " at Gibraltar and "
                + directions[1]
                + " at Dover."
            )
            test = "weekly tanker counts at both straits"
        return dict(
            id=rows[0]["source"] + "-" + end.isoformat() + "-" + target.isoformat(),
            issued=now.isoformat(timespec="seconds"),
            sealed=brief["sealed"],
            asof=end.isoformat(),
            rows=rows,
            base=base.isoformat(),
            due=target.isoformat(),
            idea=idea,
            protocol=f"Compare {test} for the weeks ending {target} and {base}. Promote only if every predicted direction holds. A flat or opposite move invalidates it.",
            state="Testing",
            result="Waiting for complete data through " + target.isoformat() + ".",
        )
    return None


def settle_shipping(test, brief, now):
    if test["state"] != "Testing":
        return test
    sealed = dt.datetime.fromisoformat(brief["sealed"])
    if (
        sealed.tzinfo is None
        or sealed > now
        or sealed <= dt.datetime.fromisoformat(test["issued"])
        or sealed.date().isoformat() <= test["due"]
    ):
        return test
    metrics = weekly_readings(brief)
    matches = []
    for old in test["rows"]:
        row = metrics.get(old["label"])
        if not row or (row["source"], row["unit"], row["base"], row["end"]) != (
            old["source"],
            old["unit"],
            test["base"],
            test["due"],
        ):
            return test
        matches.append(row)
    ok = all(
        old["change"] * new["change"] > 0 for old, new in zip(test["rows"], matches)
    )
    return dict(
        test,
        state="Promoted" if ok else "Invalidated",
        observed=matches,
        checked=sealed.isoformat(),
        result=" · ".join(f"{r['label']} {r['change']:+g} {r['unit']}" for r in matches)
        + " through "
        + test["due"]
        + ".",
    )


def shipping_test(db, book, now):
    now = now.astimezone(dt.timezone.utc)
    sessions = sorted(book["sessions"], key=lambda s: s["brief"]["sealed"])
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS sq_shipping_tests(id TEXT PRIMARY KEY, issued TEXT, body TEXT)"
        )
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT body FROM sq_shipping_tests ORDER BY issued DESC LIMIT 1"
        ).fetchone()
        last = json.loads(row[0]) if row else None
        if last and last["state"] == "Testing":
            for session in sessions:
                updated = settle_shipping(last, session["brief"], now)
                if updated is not last:
                    db.execute(
                        "UPDATE sq_shipping_tests SET body=? WHERE id=?",
                        (json.dumps(updated, allow_nan=False), last["id"]),
                    )
                    return updated
            return last
        latest = sessions[-1]["brief"]
        if dt.datetime.fromisoformat(latest["sealed"]) > now:
            return last
        proposal = propose_shipping(latest, now)
        if proposal and (not last or proposal["asof"] > last["due"]):
            db.execute(
                "INSERT INTO sq_shipping_tests VALUES(?,?,?)",
                (
                    proposal["id"],
                    proposal["issued"],
                    json.dumps(proposal, allow_nan=False),
                ),
            )
            return proposal
        return last


def paper_network(book, opening=None):
    if opening:
        return [
            dict(id=str(i), name=name, line=line, parents=[str(i - 1)] if i else [])
            for i, (name, line) in enumerate(opening["steps"])
        ]
    roles = {
        "pod.momentum": "Momentum",
        "pod.earnings_drift": "Earnings",
        "pod.overlay": "Exposure",
        "pm": "Portfolio",
        "risk": "Risk",
        "compliance": "Checks",
    }
    nodes = []
    for step in book["steps"]:
        if step["day"] != book["through"] or step["who"] not in roles:
            continue
        nodes.append(
            dict(
                id=step["id"],
                name=roles[step["who"]],
                line=step["say"],
                detail=step.get("detail", [])[:5],
                parents=[x["id"] for x in nodes if x["id"] in step["read"]],
            )
        )
    return nodes


def shipping_network(test):
    nodes = [
        dict(
            id=str(i),
            name=m["label"]
            .replace(" Strait", "")
            .replace("US distillate exports", "Exports"),
            line=f"{m['source']} · {m['value']:,} {m['unit']} through {m['end']} ({m['change']:+g}).",
            parents=[],
        )
        for i, m in enumerate(test["rows"])
    ]
    return nodes + [
        dict(
            id="research",
            name="Research",
            line=test["idea"],
            parents=[r["id"] for r in nodes],
        ),
        dict(id="protocol", name="Method", line=test["protocol"], parents=["research"]),
        dict(id="review", name="Review", line=test["result"], parents=["protocol"]),
    ]


BENCHMARK_NEWS = {"us": "SPY.US", "fr": "CAC.PA"}


def catalyst_check(db, picks, now, benchmark, through, short=False):
    """Apply a conservative veto to locally dated, already collected evidence."""
    missing = []
    flags = []
    headlines = []
    tables = (
        {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if db
        else set()
    )
    for symbol in ["general", benchmark] + [p["symbol"] for p in picks]:
        record = None
        if "ot_sources" in tables:
            record = db.execute(
                "SELECT at, body FROM ot_sources WHERE service IN ('EODHD headlines','EODHD desk headlines') AND query=? ORDER BY at DESC LIMIT 1",
                (symbol,),
            ).fetchone()
        stories = []
        if record and 0 <= now.timestamp() - record[0] <= 36 * 3600:
            try:
                for article in json.loads(record[1]).get("news", []):
                    when = dt.datetime.fromisoformat(article["date"])
                    if when.tzinfo is None:
                        when = when.replace(tzinfo=dt.timezone.utc)
                    if dt.timedelta(0) <= now - when <= dt.timedelta(
                        hours=48
                    ) and article.get("title"):
                        stories.append(article["title"][:180])
            except (TypeError, KeyError, ValueError, AttributeError):
                stories = []
        label = "market" if symbol == "general" else symbol
        if not stories:
            missing.append(label + " news")
        for title in stories:
            if re.search(
                (
                    r"\b(?:upgrad\w*|beat\w*|buyback\w*|buyout|takeover|acquisition|rall(?:y|ies)|surge\w*|short squeeze|guidance raised|raises? guidance|tender offer|merger|approval|saut|hausse|rachat|OPA|rebond|suspend\w*|halt\w*|bankruptcy|default|guerre|war)\b"
                    if short
                    else r"\b(?:warn\w*|downgrad\w*|miss(?:es|ed)?|cuts?|cutting|guidance lowered|lawsuit|investigat\w*|fraud|tariffs?|profit alert|lowers? (?:outlook|guidance)|cuts? outlook|recession|bear market|suspend\w*|resign\w*|fires?|bankrupt\w*|breach|effondrement|dégrad\w*|faillite|sanction\w*|grève\w*|repli|démission\w*|default|bankruptcy|sell[- ]?off|plunge\w*|sanctions?|halt\w*|strike|recall|dilution|war|attacks?|chute|baisse|avertissement|enquête)\b"
                ),
                title,
                re.I,
            ):
                flags.append(label + " · " + title)
        if stories:
            headlines.append(label + " · " + stories[0])
        if symbol in ("general", benchmark):
            continue
        row = (
            db.execute(
                "SELECT at,body FROM catalysts WHERE symbol=?", (symbol,)
            ).fetchone()
            if "catalysts" in tables
            else None
        )
        try:
            if "ot_sources" in tables:
                cached_date = db.execute(
                    "SELECT at,body FROM ot_sources WHERE service='EODHD desk earnings' AND query=?",
                    (symbol,),
                ).fetchone()
                if cached_date and (
                    not row
                    or cached_date[0] >= dt.datetime.fromisoformat(row[0]).timestamp()
                ):
                    row = (
                        dt.datetime.fromtimestamp(
                            cached_date[0], dt.timezone.utc
                        ).isoformat(),
                        cached_date[1],
                    )
            observed = dt.datetime.fromisoformat(row[0])
            event = dt.date.fromisoformat(json.loads(row[1])["earnings"])
            if (
                not dt.timedelta(0) <= now - observed <= dt.timedelta(days=7)
                or event < now.date()
            ):
                raise ValueError
            headlines.append(symbol + " · next earnings " + event.isoformat())
            if not through or event <= through:
                flags.append(symbol + " · earnings on " + event.isoformat())
        except (ValueError, TypeError, KeyError, IndexError):
            missing.append(symbol + " earnings date")
    if missing:
        flags.append("Unverified coverage · " + ", ".join(missing))
    return flags, headlines


def session_check(db, area, day):
    if (
        not db
        or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='sq_session_checks'"
        ).fetchone()
    ):
        return None
    row = db.execute(
        "SELECT body FROM sq_session_checks WHERE area=? AND day=?",
        (area, day.isoformat()),
    ).fetchone()
    return json.loads(row[0]) if row else None


def quote_evidence(card, info, session, local, reasons):
    """Use only the timestamped, same-session snapshot. Never mix entry dates."""
    quotes = session.get("quotes", {})
    symbol = BENCHMARK_NEWS[card["area"]]
    names = [symbol] + [p["symbol"] for p in card["picks"]]
    if session.get("error"):
        reasons.append(session["error"])
    if any(p["symbol"] not in session.get("checked", []) for p in card["picks"]):
        reasons.append("Incomplete news and earnings refresh")
    if any(name not in quotes for name in names) or not info.get("benchmarkClose"):
        reasons.append("Missing opening quotes")
        return None
    at = dt.datetime.fromisoformat(session["finished"])
    if at > local or any(
        not 0 < quotes[n]["bid"] < quotes[n]["ask"]
        or not dt.timedelta(0)
        <= at - dt.datetime.fromisoformat(quotes[n]["at"])
        <= dt.timedelta(seconds=60)
        or dt.datetime.fromisoformat(quotes[n]["at"]).astimezone(local.tzinfo).date()
        != local.date()
        for n in names
    ):
        reasons.append("Stale or invalid quotes")
        return None
    wide = [n for n in names if quotes[n]["spread"] > 20]
    if wide:
        reasons.append("Spread over 20 bps · " + ", ".join(wide))
    bench = quotes[symbol]
    move = 100 * ((bench["bid"] + bench["ask"]) / 2 / info["benchmarkClose"] - 1)
    short = card["side"] == "short"
    for pick in card["picks"]:
        q = quotes[pick["symbol"]]
        price = q["bid" if short else "ask"]
        pick.update(priorPrice=pick["price"], price=price, quote=q)
        if "cap" in pick:
            pick["paperShares"] = min(
                pick["liquidity"]["shareLimit"], int(pick["cap"] / price)
            )
    card["quoteAt"] = at.isoformat()
    card["asof"] = local.date().isoformat()
    card["view"] = (
        f"{symbol} {move:+.2f}% vs prior close · Cboe {at.astimezone(local.tzinfo):%H:%M:%S %Z}."
    )
    card["evidence"].append(
        "Cboe snapshot. "
        + ("Bid" if short else "Ask")
        + " references for stocks, midpoint for the benchmark. No assumed execution."
    )
    return move


def daily_call(card, book, opening, now, db):
    info = book["insights"]
    short = card["side"] == "short"
    direction = -1 if short else 1
    count = card["basketSize"] = info.get("basketSize", 3)
    picks = [dict(p) for p in card["picks"][:count]]
    card["picks"] = picks
    card["benchmarkWeek"] = info.get("week")
    move = opening["index"] if opening else info.get("move")
    reasons = []
    policy = []
    if not card["sample"]:
        local = now.astimezone(ZONE_PARIS if card["area"] == "fr" else ZONE_NY)
        through, policy = policy_window(card["area"], local.date())
        card["through"] = through.isoformat() if through else None
        reasons.extend(policy)
        if through:
            expected = local.date() - dt.timedelta(days=1)
            try:
                while not trading(card["area"], expected):
                    expected -= dt.timedelta(days=1)
            except ValueError:
                reasons.append("Unverified prior session")
            if expected.isoformat() != book["through"] or (
                opening and card["asof"] != local.date().isoformat()
            ):
                reasons.append("Latest prices are out of date")
        session = session_check(db, card["area"], local.date())
        if session is not None:
            move = quote_evidence(card, info, session, local, reasons)
        elif short:
            reasons.append("Opening spreads unverified")
    if info.get("week") is not None:
        card["view"] = (
            card["view"].replace(" Prior session data.", "")
            + f" Five sessions {info['week']:+.2f}%."
        )
        if direction * info["week"] <= 0:
            reasons.append(
                "Five-session momentum is not negative"
                if short
                else "Five-session momentum is not positive"
            )
    else:
        reasons.append("Five-session momentum is unavailable")
    if move is None or not direction * move > 0:
        reasons.append(
            "Benchmark weakness unconfirmed"
            if short
            else "Benchmark momentum is not positive"
        )
    if opening and opening["vol"] > 1.5:
        reasons.append("Opening volatility exceeds the limit")
    if info.get("brake") == "flat" or info.get("verdict") != "pass":
        reasons.append("The paper risk check limited exposure")
    if len({p["symbol"] for p in picks}) != count:
        reasons.append(f"Fewer than {count} eligible {card['side']} candidates")
    elif not all(
        direction * (p.get("openingMove" if opening else "momentum") or 0) > 0
        for p in picks
    ):
        reasons.append("Candidate momentum unconfirmed")
    if short:
        rebound = [p["symbol"] for p in picks if p.get("weekMove", 0) >= 0]
        if rebound:
            reasons.append("Five-session rebound · " + ", ".join(rebound))
        card["broker"] = (
            "Confirm borrow availability, fee and margin with the broker. Short losses can exceed the initial exposure."
        )
    if count == 5 and not opening:
        if any(not p.get("liquidity") or p.get("paperShares", 0) < 1 for p in picks):
            reasons.append("Insufficient liquidity or paper cash")
        gross = sum(p.get("paperShares", 0) * p["price"] for p in picks)
        if gross > min(0.5 * info.get("cash", 0), 0.15 * info.get("nav", 0)) + 0.05:
            reasons.append("Paper cash limit exceeded")
        card["exposure"] = round(gross * book["usdPerEuro"], 2)
        card["evidence"].append(
            "Paper size capped at 3% of NAV per stock and 0.1% of both average and latest volume. At least half of available paper cash stays in reserve."
        )
        card["network"].append(
            dict(
                id="liquidity",
                name="Liquidity",
                line="20 clean closes, median daily value ≥ 5M and median volume ≥ 50k shares.",
                detail=[
                    f"{p['symbol']} · {p['liquidity']['turnover']:,} {book['currency']} median daily value"
                    for p in picks
                    if p.get("liquidity")
                ],
                parents=[n["id"] for n in card["network"][-1:]],
            )
        )
    if card["sample"]:
        veto, stories = (
            ["Simulated downside news flag"] if card["area"] == "fr" else []
        ), ["Synthetic news and earnings checks"]
    else:
        veto, stories = catalyst_check(
            db, picks, local, BENCHMARK_NEWS[card["area"]], through, short=short
        )
        card["missingCoverage"] = any(v.startswith("Unverified coverage") for v in veto)
        if through and not policy:
            bank = "Fed or ECB" if card["area"] == "fr" else "Fed"
            stories.insert(0, f"No scheduled {bank} decision through {through}.")
    reasons.extend(veto)
    card["status"] = "NO-GO" if reasons else "GO"
    card["protocol"] = (
        (
            "Positive average short return by close five. Equal weights, before borrow, dividends and costs."
            if short
            else "Positive average return at the fifth available close. Equal weights, before costs."
        )
        if len(picks) == count
        else f"Wait for {count} eligible stocks."
    )
    if not card["sample"]:
        card["sessionDay"] = local.date().isoformat()
        card["ref"] = (
            card["area"]
            + "-"
            + (book.get("evaluation") or "paper")
            + "-daily-"
            + card["sessionDay"]
            + ("-opening" if opening else "")
        )
    if short:
        card["ref"] += "-short"
    card["headline"] = (
        ("Shorts" if short else "Longs")
        + " · "
        + ", ".join(x["symbol"].rsplit(".", 1)[0] for x in picks)
        if picks
        else "No eligible " + card["side"] + " candidates"
    )
    card["action"] = (
        " · ".join(
            (
                "News or earnings coverage incomplete"
                if r.startswith("Unverified coverage")
                else r
            )
            for r in reasons[:2]
        )
        if reasons
        else "Check current prices and spreads with your broker."
    )
    card["reasons"] = reasons
    risk = next(
        (flag for flag in policy if "decision" in flag or "calendar" in flag), None
    )
    if not risk:
        risk = (
            "News or earnings coverage incomplete"
            if veto and veto[0].startswith("Unverified")
            else (
                veto[0] if veto else "No flag in checked news, earnings or policy dates"
            )
        )
    card["catalysts"] = risk
    card["evidence"] += reasons + stories
    nodes = card["network"]
    nodes.append(
        dict(
            id="events",
            name="News",
            line=risk,
            detail=policy + veto + stories,
            parents=[],
        )
    )
    nodes.append(
        dict(
            id="call",
            name="Decision",
            line=card["action"],
            parents=[n["id"] for n in nodes[-2:]],
        )
    )


def desk_stack(c, area):
    if area not in DESK_NAMES:
        raise ValueError("Choose a desk")
    packet = desk_cards(c, latest=True, area=area)
    rows = [x for x in packet["cards"] if x["area"] == area]
    by_side = {x.get("side", "long"): i for i, x in enumerate(rows)}
    latest = next(iter(rows), None)
    seen = {x["ref"] for x in rows}
    scheduled_refs = set()
    if not c.demo:
        since = (
            active_evaluation(c.path.parent).get("at", "") if area != "shipping" else ""
        )
        for (body,) in c.db.execute(
            """SELECT j.value FROM sq_digests d, json_each(d.body,'$.cards') j
            WHERE d.id LIKE ? AND d.at>=? AND json_extract(j.value,'$.area')=? ORDER BY d.at DESC LIMIT 100""",
            ("%-ny" if area == "us" else "%-paris", since, area),
        ):
            card = json.loads(body)
            if not card.get("headline"):
                continue
            ref = card["ref"]
            if "Market closed" not in card.get("reasons", []):
                scheduled_refs.add(ref)
            idx = by_side.get(card.get("side", "long"))
            if (
                latest
                and idx is not None
                and area != "shipping"
                and card.get("sessionDay") == latest.get("sessionDay")
            ):
                # Always show the actual issued call rather than a later recomputation.
                if card["status"] == "GO" and rows[idx]["status"] == "NO-GO":
                    card["warning"] = (
                        "New checks block this setup. "
                        + rows[idx]["action"]
                        + ". The original decision is retained for scoring."
                    )
                    card["currentVeto"] = True
                rows[idx] = card
                seen.add(ref)
                continue
            if (
                ref not in seen
                and len(rows) < 12
                and area != "shipping"
                and not any(
                    r.get("sessionDay") == card.get("sessionDay")
                    and r.get("side", "long") == card.get("side", "long")
                    for r in rows
                )
            ):
                rows.append(card)
                seen.add(ref)
        if area == "shipping" and latest:
            for (body,) in c.db.execute(
                "SELECT body FROM sq_shipping_tests ORDER BY issued DESC LIMIT 12"
            ):
                test = json.loads(body)
                ref = "shipping-test-" + test["id"]
                if ref in seen:
                    continue
                rows.append(
                    dict(
                        area=area,
                        ref=ref,
                        title="Shipping",
                        headline=test["idea"],
                        status=test["state"],
                        test=test,
                        view=test["idea"],
                        strategy=test["protocol"],
                        action=test["result"],
                        evidence=[],
                        picks=[],
                        asof=test["asof"],
                        network=shipping_network(test),
                    )
                )
                seen.add(ref)
        with c.db:
            remember_cards(c.db, rows)
        for card in rows:
            tracked_results(c, card)
    decisions = packet["states"]
    hidden = {
        ref
        for ref, in c.db.execute(
            "SELECT ref FROM sq_hidden WHERE session=?", (c.session,)
        )
    }
    for index, row in enumerate(rows):
        row["latest"] = (
            row["sessionDay"] == latest.get("sessionDay")
            if latest and row.get("sessionDay")
            else (index == 0 if area == "shipping" else c.demo)
        )

    # Today's ready, unreviewed calls open first. Keep history in date order.
    def priority(row):
        if not row["latest"]:
            return (1, False, False)
        reviewed = bool(decisions.get(row["ref"], {}).get("decision"))
        blocked = bool(row.get("currentVeto")) or row.get("status") == "NO-GO"
        return (0, reviewed, blocked)

    rows.sort(key=priority)
    reviewed = [decisions.get(ref, {}).get("decision") for ref in scheduled_refs]
    outcomes = [
        result
        for ref, result in c.db.execute(
            "SELECT ref,outcome FROM sq_outcomes WHERE area=? AND decision='GO'",
            (area,),
        )
        if ref in scheduled_refs
    ]
    return dict(
        cards=[r for r in rows if r["ref"] not in hidden],
        states=decisions,
        score=dict(
            total=len(reviewed),
            tested=len(outcomes),
            validated=outcomes.count("Validated"),
            follow=reviewed.count("follow"),
            discard=reviewed.count("discard"),
        ),
    )


def insight_card(
    area, book, now, opening=None, sample=False, test=None, db=None, short=False
):
    key = book["through"]
    fresh = key[:10]
    evidence = []
    picks = []
    extra = {}
    if area == "shipping":
        b = book["sessions"][-1]["brief"]
        facts = b["physical"]
        flow = next((x for x in facts if x["key"] == "corridors"), None)
        if flow is None and facts:
            flow = facts[0]
        view = flow["facts"] if flow else "No comparable Atlantic flow observations."
        strategy = flow["limit"] if flow else "Wait for a complete reporting interval."
        action = (
            flow["question"]
            if flow
            else "Check feed dates before interpreting the traffic."
        )
        for x in facts:
            evidence.append(x["facts"] + " " + x["limit"] + " " + x.get("result", ""))
        if b.get("notes", {}).get("Chief analyst", {}).get("Hypothesis"):
            evidence.append(
                "Analyst hypothesis · "
                + b["notes"]["Chief analyst"]["Hypothesis"][:420]
            )
        fresh = flow["asof"] if flow else fresh
        capital = ""
        extra["readings"] = [
            dict(
                label=m["label"],
                unit=m["unit"],
                source=m["source"],
                value=m["value"],
                change=m["change"],
                end=m["end"],
                trace=m.get("trace", [])[-30:],
            )
            for m in b.get("metrics", [])
            if all(
                k in m for k in ("label", "unit", "source", "value", "change", "end")
            )
        ]
        if sample:
            test = propose_shipping(b, dt.datetime.fromisoformat(b["sealed"]))
        if test:
            fresh = test["asof"]
            key = "test-" + test["id"]
            view = test["idea"]
            strategy = test["protocol"]
            action = test["result"]
            extra.update(
                test=test,
                network=shipping_network(test),
                headline=view,
                status=test["state"],
            )
        else:
            extra.update(
                headline="Waiting for a complete weekly observation",
                status="Pending",
                network=[],
            )
        if (
            not sample
            and not test
            and (now.date() - dt.date.fromisoformat(fresh)).days > 10
        ):
            strategy = "Delayed traffic observations. " + strategy
    else:
        info = book["insights"]
        move = info["move"]
        view = book["benchmark"] + (
            f" {move:+.2f}% at the last close."
            if move is not None
            else " comparison unavailable."
        )
        picks = info.get("shorts", []) if short else info["picks"]
        strategy = (
            "Weakest 21-session returns with five-session confirmation"
            if short
            else ("Momentum" if area == "fr" else "Momentum and earnings drift")
        )
        strategy += " · " + {
            "cut": "risk limits reduced exposure",
            "refuse": "risk desk blocked exposure",
            "pass": "within paper limits",
        }.get(info["verdict"], "risk review incomplete")
        if info.get("brake") == "flat" or info.get("verdict") not in {"pass", "cut"}:
            picks = []
        action = (
            "Check price, earnings and spread for "
            + ", ".join(x["symbol"] for x in picks)
            + "."
            if picks
            else "Stand aside. No positive targets cleared the checks."
        )
        capital = "USD 100,000"
        if area == "fr":
            capital += f" · €{book['capital']:,.2f} at {book['usdPerEuro']:.5f} USD/EUR · {book['rateDate']}"
        evidence = [
            x["say"]
            for x in book["steps"]
            if x["day"] == key
            and x["kind"]
            in ("pod.targets", "pod.scale", "risk.decision", "compliance.proof")
        ]
        evidence.append(
            "Historical paper scenario. Weights are model targets. Check the latest broker quotes manually."
        )
        if area == "fr" and opening:
            key = opening["day"] + "-opening"
            fresh = opening["day"]
            view = f"First 30 minutes · benchmark {opening['index']:+.2f}% · volatility {opening['vol']:.2f}%."
            strategy = "Opening momentum after earnings and risk checks."
            evidence = [who + " · " + line for who, line in opening["steps"]]
            picks = [
                dict(
                    symbol=q["symbol"],
                    price=q["price"],
                    recent=q.get("prices", []),
                    openingMove=q["move"],
                )
                for q in opening["rows"]
                if q["decision"] == "Review"
            ]
            action = (
                "Check the opening range for "
                + ", ".join(x["symbol"] for x in picks)
                + "."
                if picks
                else "Stand aside. No opening setup cleared all checks."
            )
        else:
            view += " Prior session data."
        if not sample:
            age = (
                now.astimezone(ZONE_PARIS if area == "fr" else ZONE_NY).date()
                - dt.date.fromisoformat(fresh)
            ).days
            if age < 0 or age > 4:
                action = "Refresh stale prices before considering any setup."
                picks = []
        opening_nav = book["capital"]
        nav = info["nav"]
        base = book["budget"]
        if (
            base != 100000
            or not opening_nav > 0
            or not abs(opening_nav * book["usdPerEuro"] - base) < 0.1
        ):
            raise ValueError("Invalid paper budget")
        curve = list(sorted(book["index"].items()))
        performance = 100 * (nav / opening_nav - 1)
        gap = performance - 100 * (curve[-1][1] / curve[0][1] - 1) if curve else None
        extra.update(
            network=paper_network(book, opening),
            paper=dict(
                usd=info.get("navUSD", round(base * nav / opening_nav, 2)),
                start=base,
                performance=performance,
                gap=gap,
                proxy=book["benchmark"],
                day=book.get("evaluation"),
                through=book["through"],
                opening=book["first"] == book["through"],
            ),
            headline=(
                "Momentum may persist in "
                + ", ".join(x["symbol"].split(".")[0] for x in picks)
                if picks
                else (
                    "Prices need refreshing"
                    if "stale" in action
                    else "No long setup cleared the checks"
                )
            ),
            status="Review" if picks else "Wait",
        )
        if book.get("evaluation"):
            key = book["evaluation"] + "-" + key
            capital += " · Started " + book["evaluation"]
    card = dict(
        ref=area + "-" + key,
        area=area,
        title=DESK_NAMES[area],
        view=view,
        strategy=strategy,
        action=action,
        evidence=evidence,
        asof=fresh,
        picks=picks,
        capital=capital,
        sample=sample,
        **extra,
    )
    if area != "shipping":
        card["side"] = "short" if short else "long"
        if short:
            card["network"] = [
                dict(
                    id="weak",
                    name="Momentum",
                    line=strategy,
                    detail=[
                        f"{p['symbol']} · 21 sessions {p['momentum']:+.2f}% · 5 sessions {p['weekMove']:+.2f}%"
                        for p in picks
                    ],
                    parents=[],
                )
            ]
            card["evidence"] = [
                strategy
                + ". No overlap with positive model targets or paper long holdings."
            ]
        daily_call(card, book, opening, now, db)
    return card


def current_cards(root, db, now):
    cards = []
    period = active_evaluation(root)
    for area in DESK_NAMES:
        try:
            folder = desk_dir(root, area, period)
            book = read_desk(folder, area)
            opening = None
            if (
                area == "fr"
                and db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='sq_opening'"
                ).fetchone()
            ):
                rec = db.execute(
                    "SELECT body FROM sq_opening WHERE session='desk' AND day=?",
                    (now.astimezone(ZONE_PARIS).date().isoformat(),),
                ).fetchone()
                if rec:
                    opening = json.loads(rec[0])
            test = shipping_test(db, book, now) if area == "shipping" else None
            for short in (
                [False, True]
                if area != "shipping" and "shorts" in book["insights"]
                else [False]
            ):
                card = insight_card(
                    area,
                    book,
                    now,
                    None if short else opening,
                    test=test,
                    db=db,
                    short=short,
                )
                try:
                    status = json.loads((folder / (area + ".status")).read_bytes())
                    if not status["ok"]:
                        card["warning"] = (
                            "Last refresh failed. Showing the saved board."
                        )
                        if area != "shipping":
                            card["status"] = "NO-GO"
                            card["action"] = card["warning"]
                    card["checked"] = status["at"]
                except (OSError, ValueError, KeyError):
                    pass
                cards.append(card)
        except (KeyError, ValueError, IndexError, OSError, TypeError):
            continue
    return cards


def report_answer(title, cards):
    return dict(
        kind="desk",
        lead=title,
        insights=cards,
        sources=" · ".join(
            x["asof"] + " " + x["view"] + " " + x["strategy"] + " " + x["action"]
            for x in cards
        ),
    )


def remember_cards(db, cards):
    for x in cards:
        db.execute(
            "INSERT INTO sq_insights VALUES(?,?,?) ON CONFLICT(ref) DO UPDATE SET body=excluded.body WHERE excluded.area='shipping' AND json_extract(excluded.body,'$.test') IS NOT NULL",
            (x["ref"], x["area"], json.dumps(x, allow_nan=False)),
        )


def db_publication(db, ref):
    return db.execute(
        """SELECT min(d.at) FROM sq_digests d, json_each(d.body,'$.cards') j
        WHERE json_extract(j.value,'$.ref')=? AND d.id LIKE ?""",
        (ref, "%-ny" if ref.startswith("us-") else "%-paris"),
    ).fetchone()[0]


def grade_published(db, area):
    """Run on the daily marks job even if nobody opens the browser."""
    from types import SimpleNamespace

    digest_tables(db)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='series'").fetchone():
        return
    c = SimpleNamespace(db=db, demo=False)
    open_calls = db.execute(
        """
        SELECT j.value FROM sq_digests d, json_each(d.body,'$.cards') j
        LEFT JOIN sq_outcomes o ON json_extract(j.value,'$.ref')=o.ref
        WHERE o.ref IS NULL AND d.id LIKE ? AND json_extract(j.value,'$.area')=?
        AND json_extract(j.value,'$.sessionDay') IS NOT NULL AND json_array_length(j.value,'$.picks')=coalesce(json_extract(j.value,'$.basketSize'),3)
    """,
        ("%-ny" if area == "us" else "%-paris", area),
    ).fetchall()
    for (body,) in open_calls:
        tracked_results(c, json.loads(body))


def tracked_results(c, card):
    if c.demo or not card.get("picks"):
        return
    # Compare against a published observation, not an imaginary fill.
    first = (
        None
        if "-daily-" in card["ref"]
        else c.db.execute(
            "SELECT min(m.at) FROM ot_messages m JOIN ot_threads t ON t.id=m.thread WHERE t.session=? AND json_extract(m.body,'$.kind')='desk' AND EXISTS(SELECT 1 FROM json_each(m.body,'$.insights') j WHERE json_extract(j.value,'$.ref')=?)",
            (c.session, card["ref"]),
        ).fetchone()[0]
    )
    issued = db_publication(c.db, card["ref"])
    first = issued if "-daily-" in card["ref"] else first or issued
    if not first:
        return
    card["published"] = first
    if "-daily-" in card["ref"]:
        if "Market closed" in card.get("reasons", []):
            return
        # A manual preview can share the ref. Score only the published basket and call.
        issued_card = c.db.execute(
            """SELECT j.value FROM sq_digests d, json_each(d.body,'$.cards') j
            WHERE d.at=? AND json_extract(j.value,'$.ref')=? AND d.id LIKE ? LIMIT 1""",
            (first, card["ref"], "%-ny" if card["area"] == "us" else "%-paris"),
        ).fetchone()
        if not issued_card:
            return
        original = json.loads(issued_card[0])

        def references(x):
            return [(p["symbol"], p["price"]) for p in x["picks"]]

        if (
            references(card) != references(original)
            or card["status"] != original["status"]
        ):
            card.pop("published", None)
            return
        saved = c.db.execute(
            "SELECT body FROM sq_outcomes WHERE ref=?", (card["ref"],)
        ).fetchone()
        if saved:
            card.update(json.loads(saved[0]))
            return
    now = dt.datetime.now(dt.timezone.utc)
    for pick in card["picks"]:
        symbol = pick["symbol"]
        zone, cut = regular_session(symbol)
        at = dt.datetime.fromisoformat(first).astimezone(zone)
        start = (at.date() + dt.timedelta(days=int(at.time() >= cut))).isoformat()
        end = last_complete_day(symbol, now)
        days = {}
        series = c.db.execute(
            "SELECT bars FROM series WHERE symbol=?", (symbol,)
        ).fetchone()
        if series:
            days.update(
                {
                    b["date"]: b["close"]
                    for b in json.loads(series[0])
                    if b.get("volume", 0) > 0
                }
            )
        if c.db.execute("SELECT 1 FROM sqlite_master WHERE name='sq_marks'").fetchone():
            days.update(
                c.db.execute(
                    "SELECT day,close FROM sq_marks WHERE symbol=? AND day BETWEEN ? AND ?",
                    (symbol, start, end),
                )
            )
        closes = [
            d
            for d in sorted(days)
            if start <= d <= end
            and (
                d > card["asof"]
                or card.get("quoteAt")
                or card["ref"].endswith("-opening")
            )
            and days[d] > 0
        ]
        pick["outcomes"] = [
            (
                dict(
                    day=closes[i],
                    change=(-100 if card.get("side") == "short" else 100)
                    * (days[closes[i]] / pick["price"] - 1),
                )
                if i < len(closes)
                else None
            )
            for i in (0, 2, 4)
        ]

    if len(card["picks"]) == card.get("basketSize", 3) and card.get("protocol"):
        fifth = [p["outcomes"][2] for p in card["picks"]]
        if all(fifth):
            change = sum(mark["change"] for mark in fifth) / len(fifth)
            card["outcome"] = "Validated" if change > 0 else "Invalidated"
            card["result"] = (
                f"{change:+.2f}% mean return · original call {card['status']} · "
                + (
                    "hypothetical only"
                    if card["status"] == "NO-GO"
                    else "paper observation"
                )
            )
            if "-daily-" in card["ref"]:
                result = {k: card[k] for k in ("outcome", "result", "picks", "status")}
                with c.db:
                    c.db.execute(
                        "INSERT OR IGNORE INTO sq_outcomes VALUES(?,?,?,?,?,?)",
                        (
                            card["ref"],
                            card["area"],
                            first,
                            card["status"],
                            card["outcome"],
                            json.dumps(result, allow_nan=False),
                        ),
                    )
        else:
            card["result"] = "Waiting for every fifth close."


def scheduled(
    root, slot="manual", now=None, risk_refresh=None, session_refresh=None, clock=None
):
    now = now or dt.datetime.now(dt.timezone.utc)
    if slot not in ("manual", "paris", "ny"):
        raise ValueError("Unknown digest slot")
    local = now.astimezone(ZONE_NY if slot == "ny" else ZONE_PARIS)
    if slot != "manual" and (local.hour != 9 or not 30 <= local.minute < 36):
        return {"through": "outside schedule"}
    label = {"manual": "On demand", "paris": "09:30 Paris", "ny": "09:30 New York"}[
        slot
    ]
    key = local.date().isoformat() + "-" + slot
    with closing(
        sqlite3.connect(
            (root / "desk.sqlite").resolve().as_uri() + "?mode=rw", uri=True, timeout=10
        )
    ) as db:
        digest_tables(db)
        cards = current_cards(root, db, now)
        if not cards:
            raise ValueError("No verified desk observations")
        primary = {"ny": "us", "paris": "fr"}.get(slot)
        main = next((x for x in cards if x["area"] == primary), None)
        if (
            session_refresh
            and main
            and not db.execute("SELECT 1 FROM sq_digests WHERE id=?", (key,)).fetchone()
        ):
            active = [c for c in cards if c["area"] == primary]
            try:
                session_refresh(db, active)
                now = clock() if clock else dt.datetime.now(dt.timezone.utc)
                cards = current_cards(root, db, now)
                if session_check(db, primary, local.date()) is None:
                    raise ValueError("Missing refresh")
            except (OSError, ValueError, TypeError, sqlite3.Error):
                for candidate in cards:
                    if candidate["area"] == primary:
                        candidate.update(
                            status="NO-GO",
                            action="Opening checks unavailable",
                            warning="Could not verify opening data.",
                        )
        elif (
            risk_refresh
            and main
            and len(main["picks"]) == main.get("basketSize", 3)
            and not main.get("warning")
            and all(flag.startswith("Unverified coverage") for flag in main["reasons"])
            and not db.execute("SELECT 1 FROM sq_digests WHERE id=?", (key,)).fetchone()
        ):
            try:
                risk_refresh(db, main, confirmed=True, scheduled=True)
                now = dt.datetime.now(dt.timezone.utc)
                cards = current_cards(root, db, now)
            except (OSError, ValueError, TypeError, sqlite3.Error):
                main.update(status="NO-GO", action="Unable to refresh the risk checks.")
        through = now.isoformat(timespec="seconds")
        if slot == "manual" and (period := active_evaluation(root)):
            key += "-" + period["id"]
        if slot == "manual":
            key += "-baskets"
        packet = dict(at=through, label=label, cards=cards)
        with db:
            inserted = db.execute(
                "INSERT OR IGNORE INTO sq_digests VALUES(?,?,?)",
                (key, through, json.dumps(packet, allow_nan=False)),
            )
            if inserted.rowcount == 1:
                remember_cards(db, cards)
                # A preview or the other exchange's earlier digest may have the
                # same reference. Only the local publication can lock the call.
                for card in cards:
                    if card["area"] == primary:
                        db.execute(
                            "UPDATE sq_insights SET body=? WHERE ref=?",
                            (json.dumps(card, allow_nan=False), card["ref"]),
                        )
    return dict(through=through)


def desk_cards(c, latest=False, area=None):
    digest_tables(c.db)
    q = None
    if c.demo:
        packet = dict(
            cards=json.loads(os.environ["SLMAR_QUANT_SAMPLE_DIGEST"]),
            label="Synthetic digest",
            at=None,
        )
    else:
        if not latest:
            q = c.db.execute(
                "SELECT body FROM sq_digests WHERE at >= ? ORDER BY at DESC, rowid DESC LIMIT 1",
                (active_evaluation(c.path.parent).get("at", ""),),
            ).fetchone()
        packet = (
            json.loads(q[0])
            if q
            else dict(
                cards=current_cards(
                    c.path.parent, c.db, dt.datetime.now(dt.timezone.utc)
                ),
                label="Latest observations",
                at=None,
            )
        )
    if area:
        packet["cards"] = [card for card in packet["cards"] if card["area"] == area]
    with c.db:
        remember_cards(c.db, packet["cards"])
        state = {
            ref: dict(decision=act, rating=rating, note=note)
            for ref, act, rating, note in c.db.execute(
                """SELECT ref,action,rating,note FROM sq_actions a JOIN sq_insights i USING(ref)
                WHERE session=? AND (? IS NULL OR i.area=?) ORDER BY at DESC LIMIT 500""",
                (c.session, area, area),
            )
        }
    packet["states"] = state
    return packet


def desk_request(c, req):
    op = req["op"]
    if op == "stack":
        return desk_stack(c, req.get("area"))
    workspace = getattr(c, "area", None)
    if op == "desks":
        return desk_cards(c, req.get("latest") is True, area=workspace)
    digest_tables(c.db)
    ref = req.get("ref")
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    if op == "remove_tile":
        area = req.get("area")
        if (
            area not in DESK_NAMES
            or (workspace and area != workspace)
            or not isinstance(ref, str)
            or not c.db.execute(
                "SELECT 1 FROM sq_insights WHERE ref=? AND area=?", (ref, area)
            ).fetchone()
        ):
            raise ValueError("Unknown desk tile")
        with c.db:
            c.db.execute(
                "INSERT OR IGNORE INTO sq_hidden VALUES(?,?,?)", (c.session, ref, now)
            )
        return dict(removed=True)
    if op in ("decision", "rating"):
        if (
            not isinstance(ref, str)
            or not c.db.execute(
                "SELECT 1 FROM sq_insights WHERE ref=? AND (? IS NULL OR area=?)",
                (ref, workspace, workspace),
            ).fetchone()
        ):
            raise ValueError("Unknown insight")
        with c.db:
            c.db.execute(
                "INSERT OR IGNORE INTO sq_actions VALUES(?,?,?,'','','')",
                (c.session, ref, now),
            )
            value = req.get("value")
            if op == "decision" and value in ("follow", "discard", ""):
                c.db.execute(
                    "UPDATE sq_actions SET at=?,action=? WHERE session=? AND ref=?",
                    (now, value, c.session, ref),
                )
            elif op == "rating" and value in ("Useful", "Routine", "Unsupported"):
                note = clean(req.get("note", ""), 800).strip()
                if re.search(SECRET_PATTERN, note):
                    raise ValueError("Do not include credentials.")
                c.db.execute(
                    "UPDATE sq_actions SET at=?,rating=?,note=? WHERE session=? AND ref=?",
                    (now, value, note, c.session, ref),
                )
            else:
                raise ValueError("Choose a valid action.")
        return dict(ok=True)
    area = req.get("area", "all")
    if workspace and area in DESK_NAMES and area != workspace:
        raise ValueError("Switch to the matching workspace first.")
    if workspace and area != "followed" and not ref:
        packet = desk_stack(c, workspace)
        packet["label"] = DESK_NAMES[workspace] + " digest"
        cards = [x for x in packet["cards"] if x.get("latest")]
    else:
        packet = desk_cards(c, latest=area in DESK_NAMES, area=workspace)
        cards = packet["cards"]
    if area == "followed":
        cards = [
            json.loads(r[0])
            for r in c.db.execute(
                """SELECT i.body FROM sq_insights i JOIN sq_actions a USING(ref)
                WHERE session=? AND action='follow' AND (? IS NULL OR i.area=?)
                ORDER BY at DESC LIMIT 30""",
                (c.session, workspace, workspace),
            )
        ]
    elif ref:
        saved = c.db.execute(
            "SELECT body FROM sq_insights WHERE ref=?", (ref,)
        ).fetchone()
        cards = [json.loads(saved[0])] if saved else []
    elif area != "all":
        cards = [x for x in cards if x["area"] == area]
    if getattr(c, "area", None):
        cards = [x for x in cards if x["area"] == c.area]
    if not cards:
        raise ValueError(
            "No followed insights yet."
            if area == "followed"
            else "No completed desk observations yet."
        )
    title = (
        "Followed insights"
        if area == "followed"
        else cards[0]["title"] + " assessment" if len(cards) == 1 else packet["label"]
    )
    if len(cards) == 1:
        focus = [x["symbol"] for x in cards[0]["picks"] if x["symbol"] in c.quotes]
        c.ctx = {"focus": focus, "list": focus, "desk_ref": cards[0]["ref"]}
    record = report_answer(title, cards)
    i = c.save(
        (
            req.get("text", title)
            if req.get("text") in ("digest", "shipping", "followed")
            else title
        ),
        record,
    )
    return dict(message=c.snapshot(i), status=c.status(), states=packet["states"])
