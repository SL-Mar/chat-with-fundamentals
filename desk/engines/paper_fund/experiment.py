"""Offline matched trials for the strategies described in BENCHMARKS.md. Cannot operate on a live book."""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import math
import shutil
import sqlite3
import tempfile
from pathlib import Path

from . import config, cycle, market, sessions
from .desk.compliance import digest
from .journal import Journal
from .pods import allocation
from .lake import Lake
from .text.llm import Model

ARMS = ("rules", "stable", "unhedged", "stable-unhedged", "defensive", "contrarian", *allocation.CONTROL)
COMMITTEES = ("committee", "without-economist", "without-momentum", "without-earnings_drift")
START, QUARTER, END = "2025-12-31", "2026-09-15", "2026-12-15"


def policy(fund: config.Fund, arm: str) -> config.Fund:
    if arm not in ARMS + COMMITTEES:
        raise ValueError(f"unknown arm {arm}")
    fingerprint = [fund.digest, arm]
    if arm in allocation.CONTROL and arm != "fixed-core":
        if not fund.macro:
            raise ValueError("dynamic allocation requires --macro")
        fingerprint.append([dataclasses.asdict(r) for r in fund.macro])
    return dataclasses.replace(fund, experiment=arm, allocation="", vix_only=False, digest=digest(fingerprint))


def summarize(ledger: sqlite3.Connection, first: str, end: str, hedge: str) -> dict:
    rows = ledger.execute("SELECT date,value,long,short FROM nav WHERE date BETWEEN ? AND ? ORDER BY date",
                          (first, end)).fetchall()
    if len(rows) < 2 or rows[0][0] != first or rows[-1][0] != end:
        raise ValueError("incomplete trial window")
    peak, worst, net, gross = rows[0][1], 0., 0., 0.
    for date, value, long, short in rows:
        peak = max(peak, value)
        worst = min(worst, value / peak - 1)
        if date != first:
            net += (long + short) / value
            gross += (long - short) / value
    flows = ledger.execute("SELECT kind, SUM(abs(cash)) FROM entries WHERE date>? AND date<=? GROUP BY kind",
                           (first, end)).fetchall()
    money = dict(flows)
    # Principal cash offsets the change in marked inventory. All other flows are signed.
    attribution = {"equities": rows[-1][2] - rows[0][2], "hedge": rows[-1][3] - rows[0][3],
                   "dividend": 0., "interest": 0., "cost": 0., "tax": 0., "borrow": 0.}
    for kind, code, cash in ledger.execute(
            "SELECT kind,code,cash FROM entries WHERE date>? AND date<=? ORDER BY id", (first, end)):
        if kind in ("buy", "sell", "delist", "split"):
            kind = "hedge" if code == hedge else "equities"
        attribution[kind] += cash
    if not math.isclose(sum(attribution.values()), rows[-1][1] - rows[0][1], abs_tol=.01, rel_tol=0):
        raise ValueError("unreconciled attribution")
    return {"start": first, "end": end, "sessions": len(rows)-1, "return": rows[-1][1] / rows[0][1] - 1,
            "contribution": {k: v / rows[0][1] for k, v in attribution.items()},
            "mean_gross": gross / (len(rows)-1), "max_drawdown": worst, "mean_net": net / (len(rows)-1),
            "traded_to_initial_nav": (money.get("buy", 0) + money.get("sell", 0)) / rows[0][1],
            "friction": sum(money.get(k, 0) for k in ("cost", "tax", "borrow")),
            "cash_days": sum(not lo and not sh for _, _, lo, sh in rows[1:])}


def run(fund: config.Fund, source: Path, arm: str, start: str = START, quarter: str = QUARTER, end: str = END,
        *, model: Model | None = None, archive: Path | None = None, expected_hash: str | None = None) -> dict:
    """One fresh ledger for the entire period. Only a temporary private copy of the input is writable."""
    trial = policy(fund, arm)
    if (arm in COMMITTEES) != (model is not None):
        raise ValueError("only a committee trial requires a model")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        local = folder / "lake.sqlite"
        if any(Path(str(source) + suffix).exists() for suffix in ("-wal", "-journal")):
            raise ValueError("provide a closed snapshot")
        shutil.copyfile(source, local)
        with local.open("rb") as f:
            data_hash = hashlib.file_digest(f, "sha256").hexdigest()
        if expected_hash is not None and data_hash != expected_hash:
            raise ValueError("the input snapshot changed between trials")
        db = sqlite3.connect(local)
        days = [d for d, in db.execute("SELECT date FROM sessions WHERE date BETWEEN ? AND ? ORDER BY date",
                                      (start, end))]
        db.close()
        if not days or days[0] != start or days[-1] != end or quarter not in days:
            raise ValueError("missing trial boundary")
        for a, b in zip(days, days[1:]):
            if sessions.following(fund.market.key, a) != b:
                raise ValueError(f"unexpected session after {a}, found {b}")
        result = cycle.simulate(trial, folder, start, end, arm, minds=model is not None, model=model)
        if any(e["kind"] != "orders.frozen" for e in result):
            raise ValueError(f"stopped on {result[-1]['cycle']} with {result[-1]['body']}")
        journal = Journal(folder / arm / "journal.jsonl")
        journal.verify()
        entries = journal.entries()
        ledger = sqlite3.connect(folder / arm / "ledger.sqlite")
        dates = [d for d, in ledger.execute("SELECT date FROM nav ORDER BY date")]
        if days != dates or dates != [e["cycle"] for e in result]:
            raise ValueError("missing valuation or freeze")
        def first(kind, key):
            return next((e["cycle"] for e in entries if e["kind"] == kind and key(e["body"])), None)
        out = {"market": fund.market.key, "arm": arm, "source": data_hash, "config": trial.digest,
               "first_fill": first("exec.fill", lambda r: r["fills"]),
               "flat_trigger": first("risk.decision", lambda r: r["brake"] == "flat"),
               "nav_hash": digest(ledger.execute("SELECT * FROM nav ORDER BY date").fetchall()),
               "order_hash": digest([e["body"]["sha256"] for e in result]),
               "path": [[d, value / fund.capital, (lo + sh) / value] for d, value, lo, sh in ledger.execute(
                   "SELECT date,value,long,short FROM nav ORDER BY date")],
               "ytd": summarize(ledger, start, end, fund.benchmark),
               "three_months": summarize(ledger, quarter, end, fund.benchmark)}
        ledger.close()
        if arm in allocation.CONTROL:
            records = {e["cycle"]: dict(e["body"]["detail"]["allocation"]) for e in entries
                       if e["kind"] == "pod.scale"}
            actual = {d: net for d, _, net in out["path"]}
            for e in entries:
                if e["kind"] == "risk.decision":
                    b, day = e["body"], e["cycle"]
                    records[day].update(brake=b["brake"], target=sum(b["weights"].values()),
                                        projected=sum(b["projected"].values()), held=actual[day])
            out["allocation"] = records
        if model is not None:
            stances = [e["body"] for e in entries if e["kind"] == "cio.stance"]
            out["committee"] = {
                "model": model.name,
                "calls": sum(bool(s["view"]) for s in stances),
                "active_sessions": sum(bool(s["in_force"]) for s in stances),
                "changed_sessions": sum(s["anchor"] != s["applied"] for s in stances),
                "views": {role: sum(e["who"] == "mind." + role and bool(e["body"]["view"]) for e in entries)
                          for role in ("economist", "news", "momentum", "earnings_drift")},
            }
        if archive is not None:
            lake = Lake(local)
            try:
                benchmark = market.daily_returns(lake, [fund.benchmark], days).get(fund.benchmark, {})
            finally:
                lake.close()
            if set(benchmark) != set(days[1:]) or not all(math.isfinite(r) for r in benchmark.values()):
                raise ValueError(f"incomplete {fund.benchmark} comparison")
            out["benchmark"] = benchmark
            shutil.copytree(folder / arm, archive / arm)
        return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("arm", choices=ARMS)
    args = parser.parse_args()
    print(json.dumps(run(config.load(args.config), args.snapshot, args.arm), sort_keys=True))
