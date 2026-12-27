"""Performance analyst: once a week, proposes lessons from the graded calls. A gate in code decides what is kept.

The loop can change what a thinking desk is told. It cannot name the core: limits, brakes, compliance and
order arithmetic are code, and a lesson that mentions them is refused.
"""
from __future__ import annotations

import datetime as dt
import json
import re

from ..journal import Journal
from ..text.llm import Model, ModelError
from .roles import COMMON, ROLES, THINK

EDITABLE = frozenset(ROLES)
MIN_GRADES, ACTIVE, LIFE_DAYS, RECENT = 10, 3, 90, 8
CORE = re.compile(r"\b(limit|limits|brake|stop|compliance|risk manager|ignore|override|leverage|all in)\b", re.I)
SYSTEM = (COMMON + "You are the Performance analyst. You receive each desk's record and its recent graded calls with "
          "the reasons it gave. Find what separates its right calls from its wrong ones and write at most three "
          "lessons, each addressed to one desk, concrete enough to change its next call. Do not write a lesson "
          "for a desk with fewer than 10 graded calls. A lesson must not mention limits, brakes or compliance. "
          'Answer format: {"summary": two sentences on the week, "lessons": [{"role": desk name, "lesson": one '
          "sentence of at most 240 characters}]}.")


def new_week(date: str, previous: str | None) -> bool:
    return previous is not None and dt.date.fromisoformat(date).isocalendar()[:2] != dt.date.fromisoformat(previous).isocalendar()[:2]


def active(journal: Journal, role: str, date: str) -> list[str]:
    """The lessons a desk is currently told: accepted, not expired, the most recent few."""
    kept = [a["lesson"] for e in journal.entries() if e["kind"] == "perf.lessons" and e["cycle"] < date
            for a in e["body"]["accepted"] if a["role"] == role and a["expires"] >= date]
    return kept[-ACTIVE:]


def gate(proposals: object, board: dict[str, dict], journal: Journal, date: str) -> tuple[list[dict], list[dict]]:
    """Accepted and refused lessons. Code decides, with the reason for each refusal."""
    accepted, refused = [], []
    expires = (dt.date.fromisoformat(date) + dt.timedelta(days=LIFE_DAYS)).isoformat()
    for item in (proposals if isinstance(proposals, list) else [])[:ACTIVE]:
        role, lesson = (item.get("role"), item.get("lesson")) if isinstance(item, dict) else (None, None)
        text = " ".join(lesson.split()) if isinstance(lesson, str) else ""
        graded = board.get(role, {}).get("graded", 0) if isinstance(role, str) else 0
        why = ("not a thinking desk" if not isinstance(role, str) or role not in EDITABLE else
               f"only {graded} graded calls, {MIN_GRADES} needed" if graded < MIN_GRADES else
               "between 20 and 240 characters needed" if not 20 <= len(text) <= 240 else
               "a lesson cannot touch the core" if CORE.search(text) else
               "already told" if text in active(journal, role, date) else "")
        if why:
            refused.append({"role": str(role)[:40], "lesson": text[:240], "why": why})
        else:
            accepted.append({"role": role, "lesson": text, "expires": expires, "evidence": graded})
    return accepted, refused


def review(journal: Journal, model: Model | None, date: str, board: dict[str, dict], grades: list[dict]) -> dict:
    """Body of the perf.lessons message of the week."""
    said = {e["id"]: e["body"]["view"].get("reasons", "") for e in journal.entries() if e["kind"] in ("mind.view", "cio.stance")}
    recent = {role: [{"called": g["called"], "call": g["call"], "confidence": g["confidence"], "right": g["hit"],
                      "edge_pct": g["edge_pct"], "reasons": said.get(g["ref"], "")[:300]}
                     for g in grades if g["role"] == role][-RECENT:] for role in board}
    saw = {"date": date, "records": board, "recent_calls": recent}
    body = {"saw": saw, "said": "", "summary": "", "accepted": [], "rejected": [], "abstain": "", "model": model.name if model else ""}
    if model is None or not board:
        return {**body, "abstain": "no model configured" if model is None else "no graded call yet"}
    try:
        answer = model.ask(SYSTEM, json.dumps(saw), max_tokens=1500)
        match = re.search(r"\{.*\}", THINK.sub("", answer), re.S)
        data = json.loads(match[0]) if match else None
    except (ModelError, ValueError, RecursionError):
        return {**body, "abstain": "no usable answer from the model"}
    if not isinstance(data, dict):
        return {**body, "said": answer[:2000], "abstain": "answer out of format"}
    accepted, refused = gate(data.get("lessons"), board, journal, date)
    summary = data.get("summary") if isinstance(data.get("summary"), str) else ""
    return {**body, "said": answer[:2000], "summary": " ".join(summary.split())[:500], "accepted": accepted, "rejected": refused}
