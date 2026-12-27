"""Message kinds: which desk may write each one and what its body must hold."""
from __future__ import annotations

REQUESTERS = frozenset({"allocator", "owner", "cio", "pm", "risk", "pod.momentum", "pod.earnings_drift",
                        "pod.overlay", "pod.low_beta", "mind.momentum", "mind.earnings_drift", "mind.economist",
                        "performance", "director"})

# kind: (writer, body keys). A writer ending with a dot is a family: "pod." admits pod.momentum.
KINDS: dict[str, tuple[str, frozenset[str]]] = {
    "research.trigger": ("requester", frozenset({"name", "trigger", "ref", "date"})),
    "research.batch": ("backtester", frozenset({"start", "profile", "rules", "failure", "tests"})),
    "research.profile": ("owner", frozenset({"settings", "digest"})),
    "research.request": ("requester", frozenset({"arm", "question", "origin", "score", "end"})),
    "research.result": ("backtester", frozenset({"arm", "finding", "control", "return", "delta",
                                                "drawdown", "sessions", "snapshot", "orders"})),
    "research.received": ("requester", frozenset({"arm", "receipt"})),
    "data.event": ("steward", frozenset({"date", "snapshots", "overnight", "bars", "flagged", "rejected", "rejected_codes", "splits", "dividends",
                                         "coverage", "identity_changes", "backfill"})),
    "data.seeded": ("steward", frozenset({"start", "end", "sessions", "shares", "bars", "rejected",
                                          "closed_days_dropped"})),
    "data.replayed": ("steward", frozenset({"date", "bars"})),
    "data.reference": ("steward", frozenset({"counts", "normalized"})),
    "universe.set": ("steward", frozenset({"month", "members", "sha256"})),
    "exec.fill": ("execution", frozenset({"date", "fills", "unfilled", "orders_from"})),
    "acct.nav": ("accountant", frozenset({"date", "value", "cash", "long", "short", "ret", "positions", "splits",
                                          "dividends", "delisted", "carry", "recon", "postings", "marks", "exact"})),
    "pod.targets": ("pod.", frozenset({"pod", "targets", "detail"})),
    "pod.scale": ("pod.", frozenset({"scale", "trend", "curve", "detail"})),
    "analyst.note": ("analyst", frozenset({"symbol", "text", "cites", "flag", "expires"})),
    "mandates.applied": ("allocator", frozenset({"capacity", "allocated", "sleeves", "ownerHead", "brake", "changes"})),
    "allocation.applied": ("allocator", frozenset({"mode", "regime", "low_beta", "momentum", "cash",
                                                     "breakout_reserve", "tilt", "gross", "status"})),
    "pm.book": ("pm", frozenset({"weights", "orders", "memo", "config", "blocked"})),
    "risk.decision": ("risk", frozenset({"verdict", "brake", "drawdown", "limits", "weights", "orders", "var", "projected"})),
    "compliance.proof": ("compliance", frozenset({"checks", "result"})),
    "orders.frozen": ("cycle", frozenset({"orders", "sha256", "count", "mode", "policy"})),
    "report.draft": ("reporter", frozenset({"file", "sha256", "week"})),
    "owner.decision": ("owner", frozenset({"decision", "note"})),
    "perf.grade": ("scorekeeper", frozenset({"grades", "board"})),
    "perf.lessons": ("performance", frozenset({"saw", "said", "summary", "accepted", "rejected", "abstain", "model"})),
    "mind.view": ("mind.", frozenset({"role", "horizon", "saw", "said", "view", "abstain", "lessons", "model"})),
    "cio.stance": ("cio", frozenset({"horizon", "saw", "said", "view", "anchor", "applied", "gate", "abstain", "lessons", "model",
                                     "proposed", "status", "in_force"})),
    "cycle.skipped": ("cycle", frozenset({"reason"})),
    "cycle.stopped": ("cycle", frozenset({"desk", "reason"})),
}


class SchemaError(ValueError):
    pass


def allowed(who: str, kind: str) -> bool:
    writer = KINDS.get(kind, ("",))[0]
    if writer == "requester":
        return who in REQUESTERS
    return bool(writer) and (who == writer or (writer.endswith(".") and who.startswith(writer) and len(who) > len(writer)))


def check(who: str, kind: str, body: dict) -> None:
    """Refuse an unknown kind, a desk writing another desk's message, or a body with the wrong keys."""
    if kind not in KINDS:
        raise SchemaError(f"unknown message kind {kind!r}")
    if not allowed(who, kind):
        raise SchemaError(f"{who!r} may not write {kind!r}")
    if not isinstance(body, dict) or set(body) != KINDS[kind][1]:
        raise SchemaError(f"{kind!r} body must hold exactly {sorted(KINDS[kind][1])}")
