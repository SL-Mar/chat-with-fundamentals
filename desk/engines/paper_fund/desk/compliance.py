"""Compliance: proves the book used nothing from the future and nothing it may not trade. Waives no check."""
from __future__ import annotations

import datetime as dt
import gzip
from functools import cache
import json
import hashlib
from pathlib import Path

from .. import schemas, sessions
from ..config import Fund
from ..journal import Journal, JournalError
from ..lake import Lake
from ..pods import allocation


def _ancestors(journal: Journal, start: dict) -> list[dict]:
    known, seen, queue = {e["id"]: e for e in journal.entries()}, {}, [start]
    while queue:
        entry = queue.pop()
        if entry["id"] not in seen:
            seen[entry["id"]] = entry
            if entry["kind"] != "orders.frozen":  # an earlier frozen list was proven on its own day
                queue.extend(known[i] for i in entry["inputs"])
    return list(seen.values())


def _snapshot_intact(raw: Path, event: dict) -> bool:
    """The archived vendor file is still the one the steward recorded."""
    snapshots = event["body"]["snapshots"]
    try:
        for name in ("eod", "splits", "dividends"):
            path = raw / event["cycle"] / f"{name}.json.gz"
            if hashlib.sha256(gzip.decompress(path.read_bytes())).hexdigest() != snapshots[name]:
                return False
        return True
    except (OSError, EOFError, gzip.BadGzipFile, KeyError):
        return False


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


@cache
def engine_hash() -> str:
    root = Path(__file__).resolve().parents[1]
    return digest({str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in root.rglob("*.py")})


def policy(fund, minds, model):
    return {"market": fund.market.key, "config": fund.digest, "engine": engine_hash(), "minds": minds,
            "model": model.name if minds and model else ""}


def validate_seal(fund, journal, entry, live):
    """Independently match orders to their approved decision and clock before booking."""
    body = entry["body"]
    if body["mode"] != ("live" if live else "simulated"):
        raise JournalError("cannot mix live and simulated books")
    if body["sha256"] != digest(body["orders"]) or body["count"] != len(body["orders"]):
        raise JournalError("order digest mismatch")
    if live and not sessions.timely(fund.market.key, entry["cycle"], dt.datetime.fromisoformat(entry["at"])):
        raise JournalError("frozen outside the live order window")
    deps = [e for e in journal.entries() if e["id"] in entry["inputs"]]
    if len(deps) != 2 or [e["kind"] for e in deps] != ["risk.decision", "compliance.proof"]:
        raise JournalError("missing order proofs")
    decision, proof = deps
    if (decision["cycle"] != entry["cycle"] or proof["cycle"] != entry["cycle"]
            or decision["body"]["verdict"] not in ("pass", "cut")
            or decision["body"]["orders"] != body["orders"] or proof["body"]["result"] != "pass"
            or decision["id"] not in proof["inputs"] or not all(proof["body"]["checks"].values())):
        raise JournalError("orders inconsistent with risk and compliance")


def check_allocation(fund, chain, journal, date):
    """Independently replay the macro rule and reconcile the budget to the proposed book."""
    def body(kind):
        matches = [e["body"] for e in chain if e["kind"] == kind and e["cycle"] == date]
        return matches[0] if len(matches) == 1 else {}

    prev = next((e["body"]["detail"].get("allocation") for e in reversed(journal.entries())
                 if e["kind"] == "pod.scale" and e["cycle"] < date), None)
    try:
        plan = allocation.paper_plan(fund, date, prev, journal)
    except ValueError:
        return False
    if body("pod.scale").get("detail", {}).get("allocation") != plan:
        return False
    budget = body("allocation.applied")
    cio = body("cio.stance") if fund.allocation == "ai" else {}
    if fund.allocation == "ai" and not cio:
        return False
    expected = allocation.applied(plan, fund.limits.gross, cio.get("applied", {}).get("momentum_share"),
                                  cio.get("status", "rules"))
    low, high = allocation.tilt_limits(plan)
    if (budget != expected or not low <= budget["momentum"] <= high
            or (budget["tilt"] and (not cio or cio["status"] not in ("decided", "held")))):
        return False
    if fund.primary_mandates:
        # The integrated book is reconciled separately below using these verified budgets.
        return True
    # The PM combines overlapping names once. Neither cash bucket can finance another trade.
    weights = {}
    for event in chain:
        if event["kind"] != "pod.targets" or event["cycle"] != date:
            continue
        target = event["body"]
        if target["pod"] not in ("low_beta", "momentum"):
            return False
        for code, w in target["targets"].items():
            if code not in fund.restricted and code != fund.benchmark:
                weights[code] = weights.get(code, 0.) + budget[target["pod"]] * w * fund.limits.gross
    return body("pm.book").get("weights") == {c: round(w, 6) for c, w in weights.items()}


def check_mandates(fund, lake, journal, date, chain, decision):
    """Rebuild the approved signals and independently reconcile all pre-risk weights."""
    from . import primary

    def body(kind):
        matches = [e["body"] for e in chain if e["kind"] == kind and e["cycle"] == date]
        return matches[0] if len(matches) == 1 else {}

    try:
        cio = body("cio.stance").get("applied", {})
        scale = cio.get("exposure", body("pod.scale")["scale"])
        budgets = dict(fund.pods.values)
        if fund.allocation:
            allocation_body = body("allocation.applied")
            budgets = {k: allocation_body[k] for k in ("low_beta", "momentum")}
        elif cio:
            total = sum(budgets.values())
            share = cio["momentum_share"]
            budgets = {"momentum": total * share, "earnings_drift": total * (1-share)}
        capacity = budgets["momentum"] * fund.limits.gross
        mix = primary.plan(fund, lake, journal, date, capacity, decision["body"]["brake"])
        if mix != body("mandates.applied") or not 0 <= mix["allocated"] <= min(capacity, .10) + 1e-10:
            return False
        budgets["momentum"] = max(0., budgets["momentum"] - mix["allocated"]/fund.limits.gross)
        weights = {}
        for e in sorted(chain, key=lambda x: x["who"]):
            if e["cycle"] == date and e["kind"] == "pod.targets":
                for c, w in e["body"]["targets"].items():
                    if c != fund.benchmark and c not in fund.restricted:
                        weights[c] = weights.get(c, 0.) + budgets[e["body"]["pod"]] * w * fund.limits.gross
        for sleeve in mix["sleeves"].values():
            if sum(sleeve["targets"].values()) > sleeve["budget"] + 1e-10:
                return False
            for c, weight in sleeve["targets"].items():
                if weight < 0 or c == fund.benchmark or c in fund.restricted:
                    return False
                weights[c] = weights.get(c, 0.) + weight
        if scale < 1 and sum(weights.values()):
            weights[fund.benchmark] = -(1-scale)*sum(weights.values())
        return body("pm.book")["weights"] == {c: round(w, 6) for c, w in weights.items()}
    except primary.ERRORS:
        return False


def prove(fund: Fund, lake: Lake, journal: Journal, raw: Path, date: str, decision: dict, live: bool) -> dict:
    """Body of the compliance.proof message. `result` is "pass" only when every check holds."""
    checks: dict[str, bool] = {}
    try:
        journal.verify(incremental=not live)
        checks["journal chain intact"] = True
    except JournalError:
        checks["journal chain intact"] = False
    chain = _ancestors(journal, decision)
    checks["every input dated at or before the decision"] = all(
        e["cycle"] <= date and (e["data_asof"] or "") <= date for e in chain)
    checks["every input written by its own desk"] = all(
        schemas.allowed(e["who"], e["kind"]) for e in chain)
    events = [e for e in chain if e["kind"] == "data.event"]
    if live:  # a simulation reads a lake that already holds later sessions: it cannot claim these two
        checks["data of the session in the chain"] = bool(events) and all(e["cycle"] == date for e in events)
        events = [e for e in events if e["cycle"] == date]
        checks["archived vendor file unchanged"] = bool(events) and all(_snapshot_intact(raw, e) for e in events)
        checks["normalized session unchanged"] = bool(events) and all(
            e["body"]["snapshots"].get("normalized") == lake.day_digest(date) for e in events)
        refs = [e for e in chain if e["kind"] == "data.reference" and e["cycle"] == date]
        checks["reference inputs unchanged"] = len(refs) == 1 and (
            refs[0]["body"].get("normalized") == lake.reference_digest(date, fund.benchmark))
        last = lake.db.execute("SELECT max(date) FROM sessions").fetchone()[0]
        checks["no later session in the store"] = last == date
    if fund.allocation:
        checks["macro inputs, allocation and portfolio weights agree"] = check_allocation(fund, chain, journal, date)
    if fund.primary_mandates:
        checks["owner approvals, funding and combined targets agree"] = (
            live and check_mandates(fund, lake, journal, date, chain, decision))
    orders = decision["body"]["orders"]
    checks["no restricted instrument"] = not (fund.restricted & orders.keys())
    checks["book built on this configuration"] = any(
        e["kind"] == "pm.book" and e["body"]["config"] == fund.digest for e in chain)
    return {"checks": checks, "result": "pass" if all(checks.values()) else "fail"}
