"""The investment committee: once a week the desks give their views and the chief proposes a stance; code bounds it.

Every call is made for about three months and graded after that long. A proposed stance is applied only once
the chief has a graded record of its own (the warm-up: about three months of being watched, like a trader one
considers copying), and a stance in force is kept for three months before another can replace it.

With no model, or a model that answers out of format, every desk abstains and the fund trades the rule-based
anchor exactly: the thinking layer can only move the book inside the room code gives it.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Callable

from eodhd_lean_lake.client import Client

from ..config import Fund, Section
from .. import feedback
from ..pods import allocation
from ..journal import Journal
from ..lake import Lake
from ..text.llm import Model, ModelError
from . import facts, learn, score
from .roles import EXPOSURES, HORIZON, parse, system

SHIFT = 0.20        # how far the momentum share may move from the anchor at full trust
TIGHTEN = 0.40      # the single-share limit can be tightened by at most this much, never loosened
HOLD = HORIZON      # sessions a stance stays in force before a new one can replace it
WARMUP = 1          # graded calls of its own the chief needs before any stance of its is applied
ATTEMPTS, TOKENS = 2, 4000   # room for a model that reasons before it answers; one second try on a bad format
RETRY = " Your previous answer did not follow the answer format. Answer again with the JSON object only, with exactly those keys."
Say = Callable[[str, str, dict, list[dict]], dict]


@dataclasses.dataclass
class Stance:
    exposure: float
    momentum_share: float
    tighten: float
    avoid: set[str]
    entries: list[dict]


def _ask(model: Model | None, role: str, saw: dict, lessons: list[str], known: set[str], *, allocated=False) -> tuple[dict, str, str]:
    """(view, said, abstain): the typed view, the model's own words, and why it abstained if it did."""
    if model is None:
        return {}, "", "no model configured"
    prompt, said = system(role, lessons, allocated=allocated), ""
    for attempt in range(ATTEMPTS):
        try:
            said = model.ask(prompt if not attempt else prompt + RETRY, json.dumps(saw), max_tokens=TOKENS)
        except ModelError as exc:
            return {}, "", str(exc)
        if view := parse(role, said, known):
            return view, said[:3000], ""
    return {}, said[:3000], "answer out of format"


def anchor_share(fund: Fund) -> float:
    total = fund.pods.momentum + fund.pods.earnings_drift
    return fund.pods.momentum / total if total else 1.0


def bound(view: dict, anchor: dict, trust: float, both_desks: bool) -> tuple[dict, list[str]]:
    """What the chief asked, brought back inside its room. Returns the applied stance and what the gate changed."""
    room, notes = SHIFT * (0.5 + 0.5 * trust), []
    share = min(max(view["momentum_share"], anchor["momentum_share"] - room), anchor["momentum_share"] + room)
    share = min(max(share, 0.0), 1.0) if both_desks else anchor["momentum_share"]
    if abs(share - view["momentum_share"]) > 1e-9:
        notes.append(f"momentum share {view['momentum_share']:.2f} brought to {share:.2f} (room {room:.2f} at trust {trust:.2f})")
    asked, base = EXPOSURES.index(view["exposure"]), EXPOSURES.index(anchor["exposure"])
    step = max(base - 1, min(base + 1, asked))
    if step != asked:
        notes.append(f"exposure {view['exposure']} brought to {EXPOSURES[step]}: one step from the rule at most")
    tighten = min(max(view["tighten"], 0.0), TIGHTEN)
    return {"exposure": EXPOSURES[step], "momentum_share": round(share, 4), "tighten": round(tighten, 4)}, notes


def bound_allocation(view, anchor, plan, both):
    equity = plan["momentum"] + plan["low_beta"]
    low, high = allocation.tilt_limits(plan)
    weight = min(high, max(low, equity * view["momentum_share"])) if both else plan["momentum"]
    share = round(weight / equity, 10)
    notes = []
    if view["exposure"] != 1.:
        notes.append("Cash and breakout reserve are locked. No ETF overlay.")
    if abs(share - view["momentum_share"]) > 1e-8:
        notes.append(f"Momentum limited to {share:.2%} of the equity budget")
    return {**anchor, "momentum_share": share, "tighten": min(TIGHTEN, max(0., view["tighten"]))}, notes


def adjust(fund: Fund, applied: dict) -> Fund:
    """The fund as the committee set it for tonight. The file's digest is kept: the limits can only be tighter."""
    total = fund.pods.momentum + fund.pods.earnings_drift
    # For allocation books the allocator applies the mix separately after the committee.
    pods = {} if fund.allocation else {"momentum": total * applied["momentum_share"],
                                       "earnings_drift": total * (1 - applied["momentum_share"])}
    limits = {"name": fund.limits.name * (1 - applied["tighten"])}
    return dataclasses.replace(
        fund, pods=Section(tuple((k, pods.get(k, v)) for k, v in fund.pods.values)),
        limits=Section(tuple((k, limits.get(k, v)) for k, v in fund.limits.values)))


def meeting(date: str, previous: str | None, first: bool) -> bool:
    """The committee sits on the first night of a book, then on the first session of each week."""
    return first or learn.new_week(date, previous)


def _age(lake: Lake, since: str, date: str) -> int:
    return lake.db.execute("SELECT count(*) FROM sessions WHERE date > ? AND date <= ?", (since, date)).fetchone()[0]


def _in_force(lake: Lake, force: dict | None, proposed: dict | None, avoid: list[str], graded: int, date: str) -> tuple[dict | None, str]:
    """The stance in force after tonight and what happened: warming, decided, held or anchor."""
    if graded < WARMUP:
        return None, "warming"
    if force and _age(lake, force["since"], date) >= HOLD:
        force = None
    if force and _age(lake, force["since"], date) >= 5:
        force = {**force, "avoid": []}
    if proposed is not None and force is None:
        return {"since": date, **proposed, "avoid": avoid}, "decided"
    return force, "held" if force else "anchor"


def meet(fund: Fund, lake: Lake, journal: Journal, raw: Path, client: Client | None, model: Model | None, date: str,
         targets: dict[str, dict[str, float]], rule_scale: float, watched: set[str], say: Say, data: dict, desk=None,
         plan=None, scale_entry=None) -> Stance:
    """Run the night's committee, write every view to the journal, and return the bounded stance."""
    grades = score.grade(fund, lake, journal, date)
    record = score.board(score.history(journal) + [g for g in grades if g["role"] != "void"])
    entries = [say("scorekeeper", "perf.grade", {"grades": grades, "board": record}, [data])]
    sessions = [d for d, in lake.db.execute("SELECT date FROM sessions WHERE date < ? ORDER BY date DESC LIMIT 1", (date,))]
    previous, prior = sessions[0] if sessions else None, journal.last("cio.stance")
    sitting = meeting(date, previous, prior is None)
    if sitting and learn.new_week(date, previous) and not journal.find(date, "perf.lessons"):
        entries.append(say("performance", "perf.lessons", learn.review(journal, model, date, record, score.history(journal)),
                           [entries[0]]))
    name = model.name if model else ""
    chief = record.get("cio", {})
    anchor = {"exposure": rule_scale, "momentum_share": round(anchor_share(fund), 4), "tighten": 0.0}
    both = all(targets.get(pod) for pod in ("momentum", "earnings_drift"))
    if plan:
        equity = plan["momentum"] + plan["low_beta"]
        anchor["momentum_share"] = round(plan["momentum"] / equity, 10)
        both = bool(targets.get("momentum") and targets.get("low_beta"))
    views: dict[str, dict] = {}
    def invited(role):
        return sitting and fund.experiment != "without-" + role and (not desk or role in desk["analysts"])

    briefs = []
    if invited("economist"):
        briefs.append(("economist", facts.macro(fund, lake, date, rule_scale), set()))
    if invited("news"):
        # A desk-only replay can read archived headlines but must not start vendor downloads.
        headlines = facts.headlines(fund, lake, raw, client if model else None, date, watched)
        briefs.append(("news", headlines, watched))
    briefs += [(pod, facts.desk(fund, lake, date, pod, book, anchor["momentum_share"] if pod == "momentum"
                                else 1 - anchor["momentum_share"]), set())
               for pod, book in sorted(targets.items()) if pod != "low_beta" and book and invited(pod)]
    for role, saw, known in briefs:
        lessons = learn.active(journal, role, date)
        empty = role == "news" and not saw["items"]
        view, said, abstain = ({}, "", "no headline tonight") if empty else _ask(model, role, saw, lessons, known)
        entries.append(say(f"mind.{role}", "mind.view", {"role": role, "horizon": score.HORIZON, "saw": saw, "said": said, "view": view,
                                                         "abstain": abstain, "lessons": lessons, "model": name}, [data]))
        if view:
            views[role] = view
    lessons = learn.active(journal, "cio", date) if sitting else []
    saw = {"date": date, "anchor": anchor, "views": views, "records": record,
           "room": {"momentum_share_shift": round(SHIFT * (0.5 + 0.5 * chief.get("trust", 0.0)), 3),
                    "exposure_steps_from_rule": 1, "tighten_max": TIGHTEN}}
    if plan:
        low, high = allocation.tilt_limits(plan)
        saw["allocation"] = {k: plan[k] for k in ("regime", "low_beta", "momentum", "cash", "breakout_reserve", "signals")}
        saw["room"] = {"momentum_share_min": low / equity, "momentum_share_max": high / equity,
                       "exposure_steps_from_rule": 0, "tighten_max": TIGHTEN}
    batches, findings = feedback.inbox(journal, date) if sitting and desk else ([], [])
    if findings:
        saw["research"] = findings
    if sitting and not (fund.overlay.long_yield and fund.overlay.short_yield):
        saw["curve_shape"] = "unavailable"
    view, said, abstain = _ask(model, "cio", saw, lessons, set(), allocated=bool(plan)) if (
        views or findings or (sitting and plan)) else (
        {}, "", "no view to read" if sitting else "no meeting tonight")
    def constrain(candidate):
        if plan:
            return bound_allocation(candidate, anchor, plan, both)
        return bound(candidate, anchor, chief.get("trust", 0.0), both)

    proposed, notes = constrain(view) if view else (None, [])
    previous_body = (prior or {}).get("body", {})
    previous_force = previous_body.get("in_force")
    if plan and previous_body.get("saw", {}).get("allocation", {}).get("regime") != plan["regime"]:
        previous_force = None  # a tilt for a different risk budget expires immediately
    force, status = _in_force(lake, previous_force, proposed,
                              sorted(views.get("news", {}).get("avoid", [])), chief.get("graded", 0), date)
    applied = constrain(force)[0] if force else dict(anchor)
    entries.append(say("cio", "cio.stance", {"saw": saw, "horizon": score.HORIZON, "said": said, "view": view, "anchor": anchor, "applied": applied,
                                             "proposed": proposed or {}, "status": status, "in_force": force,
                                             "gate": notes, "abstain": abstain, "lessons": lessons, "model": name},
                       (entries[1:] if len(entries) > 1 else entries) + batches + ([scale_entry] if plan else [])))
    return Stance(applied["exposure"], applied["momentum_share"], applied["tighten"],
                  set(force["avoid"]) if force else set(), entries)
