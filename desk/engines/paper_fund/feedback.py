"""Desk profiles, bounded post-close research and dated evidence for the next CIO meeting."""
from __future__ import annotations

import json
import re
import sqlite3
import tempfile
from dataclasses import replace
from contextlib import closing
from pathlib import Path

from . import universe
from .desk.backtester import Backtester
from .desk.compliance import digest
from .journal import JournalError
from .lake import Lake
from .pods import allocation

ANALYSTS = ("economist", "news", "momentum", "earnings_drift")
TESTS = ("policy", "stable", "defensive", "contrarian", "unhedged", "stable-unhedged", "fixed-core")
SIGNALS = {
    "allocation": ("allocator", "allocation.applied", lambda b: True),
    "drawdown": ("risk", "risk.decision", lambda b: b["drawdown"] < 0),
    "orders": ("pm", "pm.book", lambda b: bool(b["orders"])),
    "rebalance": ("pod.momentum", "pod.targets", lambda b: b["targets"] and b["detail"]["rebalanced"]),
    "cut": ("pod.overlay", "pod.scale", lambda b: b["scale"] < 1),
    "loss": ("performance", "acct.nav", lambda b: b["ret"] is not None and b["ret"] < 0),
}
DEFAULTS = (("Risk review", "drawdown", "defensive"), ("Momentum quality", "orders", "stable"),
            ("Reversal check", "rebalance", "contrarian"), ("Hedge review", "cut", "unhedged"),
            ("Loss review", "loss", "fixed-core"))
GAP = 21
LOOKBACK = 63


def defaults():
    return dict(universe=None, analysts=list(ANALYSTS),
                agents=[dict(name=n, trigger=t, test=a, active=True) for n, t, a in DEFAULTS])


def validate_rules(rules, fund, start, end):
    if not isinstance(rules, dict) or set(rules) != {"code", "currency", "start", "end", "size", "cash", "price", "bars"}:
        raise ValueError("Choose a saved universe rules file")
    if (rules["code"], rules["currency"]) != (fund.market.exchange, fund.market.currency):
        raise ValueError("Universe exchange or price currency does not match the fund")

    def month(value):
        return isinstance(value, str) and re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value)

    if not (month(rules["start"]) and rules["start"] <= start[:7] <= end[:7] and
            (rules["end"] == "latest" or (month(rules["end"]) and end[:7] <= rules["end"]))):
        raise ValueError("Universe rules do not cover the trial dates")
    if (type(rules["size"]) is not int or not 1 <= rules["size"] <= 50000 or type(rules["bars"]) is not int
            or rules["bars"] not in (63, 80, 100, 115, 126) or any(
                type(v) not in (int, float) or not 0 <= v < 1e30 for v in (rules["price"], rules["cash"]))):
        raise ValueError("Invalid universe limits")
    return rules


def read(path):
    try:
        if path.stat().st_size > 32768:
            raise ValueError("Settings file too large")
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Cannot read settings JSON") from exc


def load(path, fund, start, end):
    cfg = defaults() if str(path) == "default" else read(Path(path))
    if not isinstance(cfg, dict) or set(cfg) - {"allocation"} != {"universe", "agents", "analysts"}:
        raise ValueError("Expected a desk profile from the universe builder")
    if "allocation" in cfg and cfg["allocation"] not in allocation.MODES:
        raise ValueError("Invalid allocation mode")
    if cfg["universe"] is not None:
        validate_rules(cfg["universe"], fund, start, end)
    analysts, agents = cfg["analysts"], cfg["agents"]
    if (not isinstance(analysts, list) or not all(a in ANALYSTS for a in analysts)
            or len(set(analysts)) != len(analysts) or not isinstance(agents, list) or len(agents) > 12):
        raise ValueError("Choose optional analysts and at most 12 research agents")
    names, pairs = set(), set()
    for agent in agents:
        if (not isinstance(agent, dict) or set(agent) != {"name", "trigger", "test", "active"}
                or not isinstance(agent["name"], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}", agent["name"])
                or not isinstance(agent["trigger"], str) or agent["trigger"] not in SIGNALS
                or agent["test"] not in TESTS or type(agent["active"]) is not bool):
            raise ValueError("Invalid research agent")
        if (agent["trigger"] == "allocation") != (agent["test"] == "policy"):
            raise ValueError("Pair allocation with the strategy budget comparison")
        pair = agent["trigger"], agent["test"]
        if pair in pairs or agent["name"].casefold() in names:
            raise ValueError("Duplicate agent name or trigger and test")
        pairs.add(pair)
        names.add(agent["name"].casefold())
    return cfg


def snapshot(source, target, fund, rules, start, end):
    """Use only the prepared desk lake. Never import outcomes or ranks supplied by the UI."""
    if target.exists():
        raise ValueError("Research snapshot already exists")
    if rules:
        validate_rules(rules, fund, start, end)
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
    with closing(Lake(target)) as lake:
        with lake.db:
            for table, field in (("bars", "date"), ("sessions", "date"), ("splits", "date"), ("dividends", "date"),
                                 ("series", "date"), ("earnings", "report_date")):
                lake.db.execute(f"DELETE FROM {table} WHERE {field}>?", (end,))
            lake.db.execute("DELETE FROM universe WHERE month>?", (end[:7],))
        if rules:
            months = lake.db.execute("SELECT DISTINCT substr(date,1,7) FROM sessions WHERE date>=? ORDER BY 1",
                                     (start,)).fetchall()
            for month, in months:
                codes = universe.build(fund, lake, month, rules=rules)
                if not codes:
                    raise ValueError(f"No eligible shares for {month}")
                lake.set_universe(month, codes)


def choose(entries, cfg, start):
    """The most recent matching signal per enabled agent since the last review."""
    for agent in cfg["agents"]:
        if not agent["active"]:
            continue
        who, kind, condition = SIGNALS[agent["trigger"]]
        signal = next((e for e in reversed(entries) if e["cycle"] >= start and e["kind"] == kind
                       and (e["who"] == who or kind == "acct.nav") and condition(e["body"])), None)
        if signal:
            yield who, agent, signal


def _evaluate(fund, source, start, end, desk, rules):
    from . import backtest
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        local = folder / "lake.sqlite"
        snapshot(source, local, fund, rules, start, end)
        books = {}
        # Include the parent comparisons for each strategy. Exclude all later observations.
        fund = replace(fund, macro=tuple(r for r in fund.macro if r.date < end))
        arms = ["rules"]
        for arm in desk.queue():
            family = [arm]
            while family[-1] in allocation.CONTROL:
                family.append(allocation.CONTROL[family[-1]])
            arms.extend(a for a in reversed(family) if a not in arms)
        for arm in arms:
            expected = books["rules"]["source"] if books else None
            books[arm] = backtest._trial(fund, local, arm, start, start, end, None, folder, expected)
        backtest._compare(books, start)
        for arm in desk.queue():
            books[arm]["finding"] = backtest._finding(books, arm)
        desk.publish(books)


def after_close(fund, source, journal, sealed, cfg):
    """Evaluate only after the risk-approved freeze. Inner comparisons have no desk profile."""
    if cfg is None or sealed["kind"] != "orders.frozen":
        return
    day = sealed["cycle"]
    if journal.find(day, "research.batch") or journal.find(day, "research.request"):
        return
    entries = journal.entries()
    closes = [e["cycle"] for e in entries if e["kind"] == "orders.frozen"]
    if closes[-1] != day:
        return
    prior = journal.last("research.batch")
    fresh = [d for d in closes if not prior or d > prior["cycle"]]
    if len(closes) < GAP + 1 or len(fresh) < GAP:
        return
    start = closes[-LOOKBACK-1:][0]
    rules = cfg["universe"]
    if rules:
        eligible = [d for d in closes if d[:7] >= rules["start"]]
        if len(eligible) < GAP + 1:
            return
        start = max(start, eligible[0])
        if start >= day:
            return
    jobs = list(choose(entries, cfg, max(start, fresh[0])))
    if not jobs:
        return
    desk = Backtester.attached(journal, start, sealed)
    for who, agent, signal in jobs:
        # The frozen order is the dependency boundary for the next live compliance proof.
        trigger = desk.send(who, "research.trigger", {"name": agent["name"], "trigger": agent["trigger"],
                            "ref": signal["id"], "date": signal["cycle"]}, [sealed["id"]])
        arm = allocation.paper_arm(fund) if agent["test"] == "policy" else agent["test"]
        desk.request(who, arm, signal=trigger)
    try:
        _evaluate(fund, source, start, day, desk, rules)
    except (OSError, sqlite3.Error, ValueError, JournalError, universe.NotEnoughHistory, ArithmeticError) as exc:
        # The sealed book remains valid. Failed or interrupted batches are ineligible for advice.
        failure = f"{type(exc).__name__}: {str(exc)[:240]}"
    else:
        failure = ""
    desk.send("backtester", "research.batch", dict(start=start, profile=digest(cfg), rules=rules,
              failure=failure, tests=desk.queue()), [e["id"] for e in journal.find(day, "research.received")
                                                      if e["who"] == "cio"] or [sealed["id"]])


def inbox(journal, date):
    """Only completed earlier batches, once at a subsequent committee meeting."""
    entries = journal.entries()
    consumed = {ref for e in entries if e["kind"] == "cio.stance" for ref in e["inputs"]}
    known = {e["id"]: e for e in entries}
    refs, evidence = [], []
    for batch in entries:
        if (batch["kind"] != "research.batch" or batch["who"] != "backtester" or batch["cycle"] >= date
                or batch["id"] in consumed or batch["body"]["failure"]):
            continue
        for key in batch["inputs"]:
            receipt = known[key]
            result = known[receipt["inputs"][0]]
            request = known[result["inputs"][0]]
            if (receipt["kind"] != "research.received" or receipt["who"] != "cio"
                    or result["kind"] != "research.result" or result["who"] != "backtester"
                    or request["kind"] != "research.request" or request["body"]["end"] != batch["cycle"]
                    or any(e["cycle"] != batch["cycle"] or e["data_asof"] != batch["cycle"]
                           for e in (request, result, receipt, batch))):
                raise JournalError("Research provenance mismatch")
            body = result["body"]
            evidence.append(dict(desk=request["who"], through=batch["cycle"], since=batch["body"]["start"],
                                 test=body["arm"], after_cost_return_pct=round(100 * body["return"], 4),
                                 after_cost_gap_pp=round(100 * body["delta"], 4),
                                 max_drawdown_pct=round(100 * body["drawdown"], 4), sessions=body["sessions"],
                                 control=body["control"], result=result["id"]))
        refs.append(batch)
    return refs, evidence
