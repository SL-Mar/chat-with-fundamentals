"""Reconcile mandate and core P&L to the primary book using its own fills, fees and marks."""
from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

from ..journal import Journal

CORE = "core"


def fractions(plan, code, prior):
    """Split actual inventory, preserving prior ownership of liquidity-constrained residuals."""
    pm = plan["weights"].get(code, 0)
    projected = plan["projected"].get(code, 0)
    target = plan["risk"].get(code, 0)
    if pm <= 0 or projected <= 0 or target <= 0:
        return prior
    owners = {key: v["targets"][code] / pm for key, v in plan["sleeves"].items() if code in v["targets"]}
    owners[CORE] = max(0., 1 - math.fsum(owners.values()))
    total = math.fsum(owners.values())
    filled = min(1., target / projected)
    return {k: filled * owners.get(k, 0.) / total + (1-filled) * prior.get(k, 0.)
            for k in sorted(owners.keys() | prior.keys()) if owners.get(k) or (filled < 1 and prior.get(k))}


def settle(previous, plan, nav, missed):
    """Assign overnight gains to old owners and intraday gains to the post-fill inventory."""
    postings = defaultdict(list)
    carry = 0.
    for kind, code, shares, price, cash in nav["postings"]:
        if code:
            postings[code].append((kind, shares, price, cash))
        elif kind != "capital":
            carry += cash
    holdings, detail = {}, []
    pnl, costs, exposure = defaultdict(float), defaultdict(float), defaultdict(float)
    pnl[CORE] = carry
    for code in sorted(previous.keys() | postings.keys()):
        old, mark, owners = previous.get(code, (0., 0., {CORE: 1.}))
        split, trade, price, income, fee = 0., 0., 0., 0., 0.
        for kind, n, px, cash in postings[code]:
            if kind == "split":
                split += n
            elif kind in ("buy", "sell", "delist"):
                trade += n
                price = px
            elif kind == "dividend":
                income += cash
            elif kind in ("cost", "tax"):
                fee -= cash
            else:
                raise ValueError(f"Unknown posting {kind}")
        held, end = old + split, old + split + trade
        close = nav["marks"][code][1] if end else price
        # A purely internal reassignment happens at the close. A missed order carries its old owners.
        cross = price if trade else close
        new = fractions(plan, code, owners) if end > 0 and code not in missed else owners
        if end:
            holdings[code] = (end, close, new)
        parts = sorted(owners.keys() | new.keys())
        changes = {k: end*new.get(k, 0.) - held*owners.get(k, 0.) for k in parts}
        turnover = sum(abs(v) for v in changes.values() if v * trade > 0)
        for k in parts:
            a, b = owners.get(k, 0.), new.get(k, 0.)
            charge = fee * abs(changes[k]) / turnover if changes[k] * trade > 0 else 0.
            result = a*(held*cross - old*mark + income) + b*end*(close-cross) - charge
            pnl[k] += result
            costs[k] += charge
            exposure[k] += b*end*close
            if k != CORE and (a or b):
                detail.append(dict(code=code, key=k, before=a*held, after=b*end, net=trade, price=price,
                                   value=b*end*close, cost=charge, pnl=result, missed=code in missed))
    return holdings, dict(pnl=dict(pnl), costs=dict(costs), exposure=dict(exposure), detail=detail)


def series(fund, entries):
    """Only use PM plans in the ancestry of a successful freeze, even after an interrupted close."""
    by_id = {e["id"]: e for e in entries}
    plans, rows, holdings = {}, [], {}
    prior = fund.capital
    cumulative = defaultdict(float)
    for e in entries:
        day, body = e["cycle"], e["body"]
        if e["kind"] == "acct.nav":
            fill = by_id[e["inputs"][0]]["body"]
            due = fill["orders_from"]
            plan = plans[due] if due else {}
            holdings, totals = settle(holdings, plan, body, set(fill["unfilled"]))
            nav = body["exact"][0]
            gap = nav - prior - math.fsum(totals["pnl"].values())
            if not math.isfinite(gap) or abs(gap) > .01:
                raise ValueError(f"Attribution failed to reconcile on {day}")
            for key, value in totals["pnl"].items():
                cumulative[key] += value
            rows.append(dict(day=day, nav=nav, cash=body["exact"][1], prior=prior, gap=gap,
                             fills=fill["fills"], missed=fill["unfilled"], due=due, cumulative=dict(cumulative),
                             plan=None, **totals))
            prior = nav
        if e["kind"] == "orders.frozen":
            if not body["policy"].get("primary_mandates") or body["policy"]["config"] != fund.digest:
                raise ValueError("This book does not use this primary mandate configuration")
            risk = by_id[e["inputs"][0]]
            pm = by_id[risk["inputs"][0]]
            sources = [by_id[i] for i in pm["inputs"]]
            mix, = [v["body"] for v in sources if v["kind"] == "mandates.applied"]
            budget = next((v["body"] for v in sources if v["kind"] == "allocation.applied"), {})
            if not rows or rows[-1]["day"] != day or rows[-1]["plan"] is not None:
                raise ValueError("Unmatched order freeze")
            plan = dict(**mix, weights=pm["body"]["weights"], risk=risk["body"]["weights"],
                        projected=risk["body"]["projected"], limits=risk["body"]["limits"],
                        orders=body["orders"], mode=budget.get("mode", "standard"),
                        defense=budget.get("low_beta", 0)*fund.limits.gross, seal=e["hash"], ref=e["id"])
            plans[e["id"]] = plan
            rows[-1]["plan"] = plan
    return rows


def write(fund, book, *, exercise=False, control=None):
    journal = Journal(book / "journal.jsonl")
    journal.verify()
    rows = series(fund, journal.entries())
    if control:
        if [r["day"] for r in rows] != [d for d, _ in control]:
            raise ValueError("The reference series must cover exactly the same closes")
        for r, (_, value) in zip(rows, control):
            r["control"] = value
    payload = json.dumps(dict(rows=rows, capital=fund.capital, currency=fund.market.currency,
                              exercise=exercise), allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    html = Path(__file__).parents[1].joinpath("primary.html").read_text().replace("__PRIMARY__", payload)
    result = book / "primary.html"
    result.write_text(html)
    return result
