"""Scorekeeper: code grades every call once its horizon has passed. No model here.

A call is graded against what the same market did, so a rising market does not make every desk look right:
the index calls against zero, a desk's book against the index fund, the chief's stance against the anchor.
"""
from __future__ import annotations

from ..config import Fund
from ..journal import Journal
from ..lake import Lake
from .facts import basket_return
from .roles import HORIZON as HORIZON

PRIOR = 20   # graded calls it takes to earn half of the trust a record deserves


def _window(lake: Lake, start: str, date: str, horizon: int) -> list[str] | None:
    rows = [d for d, in lake.db.execute("SELECT date FROM sessions WHERE date >= ? AND date <= ? ORDER BY date LIMIT ?",
                                        (start, date, horizon + 1))]
    return rows if len(rows) == horizon + 1 else None


def _books(journal: Journal, day: str) -> dict[str, dict[str, float]]:
    return {e["body"]["pod"]: e["body"]["targets"] for e in journal.find(day, "pod.targets")}


def _stance_return(mix: dict, books: dict, invested: dict, index: float) -> float:
    """Static proposed allocation, no rebalancing or costs. Realized alpha needs paired NAVs."""
    share = mix["momentum_share"]
    other = "low_beta" if "low_beta" in invested else "earnings_drift"
    long = share * books.get("momentum", 0) + (1 - share) * books.get(other, 0)
    deployed = share * invested.get("momentum", 0) + (1 - share) * invested.get(other, 0)
    return long - (1 - mix["exposure"]) * deployed * index


def _edges(fund: Fund, lake: Lake, journal: Journal, entry: dict, window: list[str]) -> list[tuple[str, str, float]]:
    """(role, call, edge) for one message: the call was right when the edge is positive and the call was up."""
    body, index = entry["body"], basket_return(lake, {fund.benchmark: 1.0}, window)
    if index is None:
        return []
    targets = _books(journal, entry["cycle"])
    books = {pod: basket_return(lake, weights, window) for pod, weights in targets.items() if weights}
    invested = {pod: sum(weights.values()) for pod, weights in targets.items()}
    if entry["kind"] == "cio.stance":
        mix = body.get("proposed") or body["applied"]   # graded on what it proposed, applied or not (warm-up included)
        if all(mix[k] == body["anchor"][k] for k in ("exposure", "momentum_share")):
            return []  # the chief stayed on the anchor: nothing of its own to grade
        if None in books.values():
            return []
        gross = fund.limits.gross * (fund.pods.momentum + fund.pods.earnings_drift)
        if plan := body.get("saw", {}).get("allocation"):
            gross = fund.limits.gross * (plan["momentum"] + plan["low_beta"])
        edge = _stance_return(mix, books, invested, index) - _stance_return(body["anchor"], books, invested, index)
        return [("cio", body["view"]["call"], gross * edge)]
    role, view = body["role"], body["view"]
    if role in ("economist", "news"):
        out = [(role, view["call"], index)]
        for code in view.get("avoid", []):
            moved = basket_return(lake, {code: 1.0}, window)
            if moved is not None:
                out.append(("news.avoid", "down", moved - index))
        return out
    return [(role, view["call"], books[role] - index)] if books.get(role) is not None else []


def grade(fund: Fund, lake: Lake, journal: Journal, date: str) -> list[dict]:
    """Grades of every call whose horizon ended by this session and that was not graded before."""
    entries = journal.entries()
    done = {g["ref"] for e in entries if e["kind"] == "perf.grade" for g in e["body"]["grades"]}
    out = []
    for entry in entries:
        if entry["kind"] not in ("mind.view", "cio.stance") or entry["body"]["abstain"] or entry["id"] in done:
            continue
        horizon = entry["body"].get("horizon")
        if not isinstance(horizon, int) or horizon <= 0:
            continue  # never re-grade legacy calls under a new policy
        window = _window(lake, entry["cycle"], date, horizon)
        if window is None:
            continue
        confidence = entry["body"]["view"]["confidence"]
        for role, call, edge in _edges(fund, lake, journal, entry, window):
            hit = edge > 0 if call == "up" else edge < 0
            out.append({"ref": entry["id"], "role": role, "called": entry["cycle"], "call": call, "confidence": confidence,
                        "edge_pct": round(100 * edge, 3), "hit": hit, "brier": round((confidence - hit) ** 2, 4)})
        if not any(g["ref"] == entry["id"] for g in out):
            out.append({"ref": entry["id"], "role": "void", "called": entry["cycle"], "call": "", "confidence": confidence,
                        "edge_pct": 0.0, "hit": False, "brier": 0.0})
    return out


def history(journal: Journal) -> list[dict]:
    return [g for e in journal.entries() if e["kind"] == "perf.grade" for g in e["body"]["grades"] if g["role"] != "void"]


def board(grades: list[dict]) -> dict[str, dict]:
    """Each desk's record: calls graded, hit rate, Brier score and the trust it has earned (0 to 1)."""
    out: dict[str, dict] = {}
    for role in sorted({g["role"] for g in grades}):
        mine = [g for g in grades if g["role"] == role]
        brier = sum(g["brier"] for g in mine) / len(mine)
        skill = max(0.0, 1 - brier / 0.25)   # 0.25 is the score of always saying 50 %
        out[role] = {"graded": len(mine), "hit_rate": round(sum(g["hit"] for g in mine) / len(mine), 3),
                     "brier": round(brier, 4), "trust": round(skill * len(mine) / (len(mine) + PRIOR), 3)}
    return out
