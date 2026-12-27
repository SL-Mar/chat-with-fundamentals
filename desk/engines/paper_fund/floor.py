"""The trading floor: the journal replayed as desks talking to each other. One self-contained page."""
from __future__ import annotations

import json
from collections import Counter
from html import escape
from pathlib import Path

from eodhd_lean_lake.client import SIGNUP

from .config import Fund

TEMPLATE = Path(__file__).with_name("floor.html")
NOTES = {"live": "Live paper book: every order list was sealed before the prices that filled it existed.",
         "simulated": "Simulated book: replayed on stored sessions, nothing was decided in advance.",
         "demo": "Demonstration on invented prices: no real company, no real result."}
SCALES = {1.0: "full exposure", 0.6: "exposure cut to 60 %", 0.3: "exposure cut to 30 %"}


def _orders(orders: dict, count: int = 4) -> list[str]:
    largest = sorted(orders.items(), key=lambda kv: -abs(kv[1]))[:count]
    return [f"{'Buy' if shares > 0 else 'Sell'} {abs(shares):,} {code}" for code, shares in largest]


def _data(body: dict) -> tuple[str, str, list[str]]:
    return f"I loaded {body.get('bars', 0):,} price bars for this session.", "ok", []


def _universe(body: dict) -> tuple[str, str, list[str]]:
    return f"New month. I ranked the market and kept the {body.get('members', len(body.get('codes', [])))} most traded shares.", "ok", []


def _fill(body: dict) -> tuple[str, str, list[str]]:
    fills, missed = body["fills"], body["unfilled"]
    if not fills and not missed:
        return "No order was waiting for this morning's open.", "ok", []
    text = f"I filled {len(fills)} of yesterday's sealed orders at this morning's open."
    return text + (f" {len(missed)} could not trade." if missed else ""), "cut" if missed else "ok", []


def _nav(body: dict) -> tuple[str, str, list[str]]:
    detail = [f"Long book: {body.get('long', 0):,.0f}", f"Hedge: {body.get('short', 0):,.0f}"]
    return f"The fund is worth {body['value']:,.0f}. Day {body['ret']:+.2%}. The books agree twice over.", "ok", detail


def _targets(body: dict) -> tuple[str, str, list[str]]:
    names = sorted(body["targets"], key=lambda c: -body["targets"][c])[:5]
    if not names:
        return "Nothing meets my rule today.", "ok", []
    if body["pod"] == "low_beta":
        return f"I selected {len(body['targets'])} low-beta stocks.", "ok", ["Holdings include " + ", ".join(names)]
    rule = ("the strongest shares of the last twelve months" if body.get("pod") == "momentum"
            else "shares that beat their earnings forecast, confirmed by the price")
    return f"I want {len(body['targets'])} shares: {rule}.", "ok", ["Largest: " + ", ".join(names)]


def _scale(body: dict) -> tuple[str, str, list[str]]:
    if plan := body.get("detail", {}).get("allocation"):
        s = plan["signals"]
        notes = []
        if s:
            notes += [f"US observation {s['observed']} · VIX {s['vix']:.2f} · futures slope {s['vx_slope']:+.2%}",
                      f"Available {s['available_at']}"]
            if "rate" in s:
                notes.append(f"{s['rate']} slope changes in bp: {s['changes_bp']}. Shock: {s['shock']}.")
            if "raw" in plan:
                notes.append(f"Signal {plan['raw']} · confirmation {plan['streak']} of 3")
        return (f"{plan['regime'].capitalize()} budget. Low beta {plan['low_beta']:.0%}, "
                f"momentum {plan['momentum']:.0%}."), "ok", notes
    if body.get("detail", {}).get("warming"):
        return "Waiting for a full trend history. Hold cash.", "cut", []
    trend = "The index is above its trend" if body.get("trend") else "The index is below its trend"
    curve = {True: ", the yield curve is normal", False: ", the yield curve is inverted"}.get(body.get("curve"), "")
    return f"{trend}{curve}: {SCALES.get(body['scale'], body['scale'])}.", "ok" if body["scale"] == 1.0 else "cut", []


def _allocation(body):
    return (f"{body['mode'].upper()} · {body['regime']}. Allocate {body['low_beta']:.1%} to low beta and "
            f"{body['momentum']:.1%} to momentum.", "ok", [
                f"Cash {body['cash']:.0%} plus {body['breakout_reserve']:.0%} reserved in cash",
                f"Momentum change {100 * body['tilt']:+.1f} pp · {body['status']}",
                f"Long limit {body['gross']:.1%} before risk checks"])


def _mandates(body):
    added = body["allocated"]
    detail = [f"Momentum capacity {body['capacity']:.2%} before mandates, {body['capacity']-added:.2%} after"]
    for key, sleeve in body["sleeves"].items():
        detail.append(f"{key[:8]} · {sleeve['status']} · budget {sleeve['budget']:.2%} · "
                      f"stock targets {sum(sleeve['targets'].values()):.2%}")
    return f"Primary paper mandates receive {added:.2%} before portfolio limits.", "ok", detail


def _note(body: dict) -> tuple[str, str, list[str]]:
    flagged = body.get("flag") not in (None, "none")
    tail = " I flag it: no purchase for a week." if flagged else ""
    return f"{body['symbol']}: {body.get('text', '')}{tail}", "cut" if flagged else "ok", []


def _book(body: dict) -> tuple[str, str, list[str]]:
    orders = body["orders"]
    text = (f"I blend the strategies into one book of {len(body['weights'])} names and propose {len(orders)} orders."
            if orders else f"The book of {len(body['weights'])} names is where I want it. No order today.")
    return text, "ok", _orders(orders)


def _risk(body: dict) -> tuple[str, str, list[str]]:
    limits = Counter(item["limit"] for item in body["limits"])
    detail = [f"{name}: applied {n} time{'s' if n > 1 else ''}" for name, n in sorted(limits.items())]
    if "projected" in body:
        detail.append(f"Net target {sum(body['weights'].values()):.2%}, projected after orders {sum(body['projected'].values()):.2%}")
    if body.get("var") is not None:
        detail.insert(0, f"Value at risk: on 1 day in 20 the allowed book would lose more than {body['var']:.2%} of the fund")
    detail.insert(0, f"Drawdown from the peak: {body['drawdown']:.2%}")
    brake = {"half": " Drawdown brake: half size.", "flat": " Drawdown stop. Continue exits until flat, then wait for owner release."}
    if body["verdict"] == "refuse":
        return "Cannot evaluate this book. No orders released.", "stop", detail
    if body["verdict"] == "pass":
        return f"Inside every limit. {len(body['orders'])} orders allowed.", "ok", detail
    tone = "stop" if body["verdict"] == "refuse" or body["brake"] == "flat" else "cut"
    return f"I cut the book: {len(body['orders'])} orders allowed.{brake.get(body['brake'], '')}", tone, detail


def _proof(body: dict) -> tuple[str, str, list[str]]:
    failed = [name for name, ok in body["checks"].items() if not ok]
    if failed:
        return "Proof failed: " + ", ".join(failed) + ".", "stop", []
    return f"{len(body['checks'])} checks passed. Nothing dated after the decision was used.", "ok", list(body["checks"])


def _frozen(body: dict) -> tuple[str, str, list[str]]:
    if not body["count"]:
        return "Nothing to seal tonight.", "ok", []
    return (f"{body['count']} orders sealed, seal {body['sha256'][:12]}. The trader will try to fill them at the next open.",
            "ok", _orders(body["orders"]))


def _stopped(body: dict) -> tuple[str, str, list[str]]:
    return f"Cycle stopped: {body.get('reason', '')}. Nothing trades.", "stop", []


def _sure(view: dict) -> str:
    return f"{view['confidence']:.0%} sure. {view['reasons']}"


def _view(body: dict) -> tuple[str, str, list[str]]:
    view, role = body["view"], body["role"]
    if body["abstain"]:
        return f"I abstain tonight: {body['abstain']}.", "cut", []
    if role == "economist":
        text = f"Regime {view['regime'].replace('_', ' ')}. I call the index {view['call']} over {body.get('horizon', 'an unrecorded number of')} sessions, {_sure(view)}"
    elif role == "news":
        avoid = f" Do not buy {', '.join(view['avoid'])} this week." if view["avoid"] else ""
        text = f"News tone {view['tone']:+.1f}. I call the index {view['call']}, {_sure(view)}{avoid}"
    else:
        text = (f"I ask for {view['request']:.0%} of the long book. My book will "
                f"{'beat' if view['call'] == 'up' else 'lag'} the index over {body.get('horizon', 'an unrecorded number of')} sessions, {_sure(view)}")
    return text, "ok", [f"Lesson applied: {lesson}" for lesson in body["lessons"]]


def _stance(body: dict) -> tuple[str, str, list[str]]:
    applied, anchor = body["applied"], body["anchor"]
    detail = [f"Rule-based anchor: exposure {anchor['exposure']}, momentum {anchor['momentum_share']:.0%} of the long book"]
    detail += [f"Gate: {note}" for note in body["gate"]] + [f"Lesson applied: {lesson}" for lesson in body["lessons"]]
    detail += [f"Research through {r['through']} · {r['test']} vs {r['control']} {r['after_cost_gap_pp']:+.2f} pp"
               for r in body["saw"].get("research", [])]
    force, status = body.get("in_force"), body.get("status", "")
    mine = (f"exposure {applied['exposure']}, momentum {applied['momentum_share']:.0%} of the long book, "
            f"single-share limit tightened by {applied['tighten']:.0%}")
    if force and status != "decided":
        detail.insert(0, f"In force since {force['since']}, kept about three months: {mine}")
    if body["abstain"]:
        return (f"My stance of {force['since']} stays in force ({body['abstain']})." if force
                else f"I stay on the rule-based anchor: {body['abstain']}."), "ok" if force else "cut", detail
    if status in ("warming", "held"):
        asked = body["proposed"]
        why = ("I am in my warm-up: my calls are graded for about three months before any is applied. The fund trades "
               "the rule-based anchor." if status == "warming" else f"My stance of {force['since']} stays in force until it is three months old.")
        return (f"{why} Tonight I would set exposure {asked['exposure']}, momentum {asked['momentum_share']:.0%}. "
                f"{body['view']['reasons']}"), "cut" if status == "warming" else "ok", detail
    text = (f"Stance {body['view']['stance'].replace('_', ' ')}: exposure {applied['exposure']}, momentum "
            f"{applied['momentum_share']:.0%} of the long book, single-share limit tightened by {applied['tighten']:.0%}. "
            f"{body['view']['reasons']}")
    return text, "cut" if body["gate"] else "ok", detail


def _grades(body: dict) -> tuple[str, str, list[str]]:
    graded = [g for g in body["grades"] if g["role"] != "void"]
    detail = [f"{role}: {r['graded']} graded, {r['hit_rate']:.0%} right, trust {r['trust']:.2f}" for role, r in body["board"].items()]
    if not graded:
        return "No new call could be graded today.", "ok", detail
    return f"I checked {len(graded)} static forecasts. {sum(g['hit'] for g in graded)} were right.", "ok", detail


def _lessons(body: dict) -> tuple[str, str, list[str]]:
    if body["abstain"]:
        return f"No review this week: {body['abstain']}.", "cut", []
    detail = [f"Kept for {a['role']} ({a['evidence']} graded calls): {a['lesson']}" for a in body["accepted"]]
    detail += [f"Refused ({r['why']}): {r['lesson']}" for r in body["rejected"]]
    return (f"{body['summary']} {len(body['accepted'])} lessons kept by the gate, {len(body['rejected'])} refused.",
            "ok" if body["accepted"] or not body["rejected"] else "cut", detail)


def _shown(saw: object) -> list[str]:
    """What a thinking desk was given, as short lines."""
    out = []
    for key, value in (saw.items() if isinstance(saw, dict) else []):
        if key == "research":
            out += [f"{r['test']} · {r['since']} to {r['through']} · {r['after_cost_gap_pp']:+.2f} pp vs {r['control']}"
                    for r in value]
        elif key == "items":
            out += [f"{i['id']} {i['about']}: {i['title']}" for i in value[:8]] or ["no headline"]
        elif isinstance(value, dict):
            out.append(f"{key}: " + "; ".join(f"{k} {json.dumps(v) if isinstance(v, (dict, list)) else v}" for k, v in value.items())[:420])
        else:
            out.append(f"{key}: {', '.join(map(str, value)) if isinstance(value, list) else value}"[:200])
    return out[:24]


def _plain(text: str):
    return lambda body: (text, "ok", [])


def _result(body: dict) -> tuple[str, str, list[str]]:
    return body["finding"], "ok", [
        f"Return {body['return']:+.2%} over {body['sessions']} sessions",
        f"Maximum drawdown {body['drawdown']:.2%}",
        f"Control · {body['control']} · gap {100 * body['delta']:+.2f} pp",
        f"Order hash {body['orders'][:12]}"]


SAY = {"data.event": _data, "data.replayed": _data, "universe.set": _universe, "exec.fill": _fill, "acct.nav": _nav,
       "research.profile": lambda b: ("Research settings applied", "ok", [
           a["name"] + (" · active" if a["active"] else " · paused") for a in b["settings"]["agents"]]),
       "research.trigger": lambda b: (f"{b['name']} triggered by {b['trigger']} on {b['date']}", "ok", [b["ref"]]),
       "research.batch": lambda b: (("Review incomplete. " + b["failure"], "cut", []) if b["failure"] else
                                    ("Findings ready for the next committee meeting.", "ok", b["tests"])),
       "research.request": lambda b: (b["question"], "ok", [b["origin"], f"{b['score']} to {b['end']}"]),
       "research.result": _result,
       "research.received": lambda b: (b["receipt"], "ok", []),
       "allocation.applied": _allocation, "mandates.applied": _mandates,
       "pod.targets": _targets, "pod.scale": _scale, "analyst.note": _note, "pm.book": _book, "risk.decision": _risk,
       "compliance.proof": _proof, "orders.frozen": _frozen, "cycle.stopped": _stopped,
       "mind.view": _view, "cio.stance": _stance, "perf.grade": _grades, "perf.lessons": _lessons,
       "cycle.skipped": lambda body: (f"No cycle: {body.get('reason', '')}.", "cut", []),
       "owner.decision": lambda body: (f"Owner's decision: {body.get('decision', '')}.", "ok", []),
       "report.draft": _plain("The weekly letter is drafted. Every figure comes from the ledger."),
       "data.reference": _plain("Index fund, yields, earnings dates and sectors are up to date."),
       "data.seeded": _plain("History loaded from stored vendor files.")}
FROM_VENDOR = ("data.event", "data.replayed", "data.reference", "data.seeded")


def steps(entries: list[dict]) -> list[dict]:
    """One spoken line per journal message, with the desks whose messages it read."""
    author, out = {e["id"]: e["who"] for e in entries}, []
    for entry in entries:
        text, tone, detail = SAY.get(entry["kind"], _plain(entry["kind"]))(entry["body"])
        heard = ["eodhd"] if entry["kind"] in FROM_VENDOR else sorted({author[i] for i in entry["inputs"] if i in author})
        extra = {}
        if entry["kind"] == "allocation.applied":
            extra["budget"] = entry["body"]
        elif entry["kind"] == "risk.decision" and entry["body"].get("verdict") != "refuse":
            extra["projected"] = sum(entry["body"].get("projected", {}).values())
        out.append({**extra, "id": entry["id"], "day": entry["cycle"], "who": entry["who"], "kind": entry["kind"],
                    "say": text[:700], "tone": tone, "detail": detail,
                    "saw": _shown(entry["body"].get("saw")), "said": str(entry["body"].get("said", ""))[:1500],
                    "board": entry["body"]["board"] if entry["kind"] == "perf.grade" else None,
                    "kept": entry["body"]["accepted"] if entry["kind"] == "perf.lessons" else None, "heard": heard, "at": entry["at"],
                    "read": [i for i in entry["inputs"] if i in author], "seal": entry["hash"][:12],
                    "value": entry["body"]["value"] if entry["kind"] == "acct.nav" else None})
    return out


def render(fund: Fund, entries: list[dict], mode: str, index: dict[str, float] | None = None,
           *, report: str | None = None, committee: dict | None = None) -> str:
    """The floor page. `index` holds the ETF proxy's total-return level on each session, for the comparison curve."""
    acted = next((e["cycle"] for e in entries if e["kind"] not in FROM_VENDOR), None)
    entries = [e for e in entries if acted is None or e["cycle"] >= acted]   # the nights of loading history are not replayed
    index = {day: close for day, close in (index or {}).items() if acted is None or day >= acted}
    data = {"fund": fund.name.upper(), "currency": fund.market.currency, "capital": fund.capital, "note": NOTES[mode],
            "mode": mode, "signup": SIGNUP, "benchmark": fund.benchmark, "index": index or {}, "steps": steps(entries)}
    if committee:
        data["committee"] = committee
    if report:
        data["report"] = report
    payload = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c").replace("&", "\\u0026")
    return (TEMPLATE.read_text().replace("__TITLE__", escape(f"SLMar Quant · {fund.name.upper()}: the floor"))
            .replace("__DATA__", payload))
