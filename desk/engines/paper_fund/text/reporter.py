"""Reporter: drafts the weekly letter from the ledger and the journal. Drafts only: the owner publishes.

Every figure is written by this code from the ledger. A model, if one is configured, may add a short
comment, kept only when it contains no figure that is not already in the letter and no promise.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from eodhd_lean_lake.client import SIGNUP

from .. import market
from ..config import Fund
from ..desk.ledger import Ledger
from ..journal import Journal
from ..lake import Lake
from .llm import Model, ModelError

WEEK = 5
BANNED = re.compile(r"\b(guarantee\w*|risk[- ]free|sure thing|will (?:rise|gain|return|outperform)|buy now|you should)\b", re.I)
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
SYSTEM = ("You write two or three plain sentences commenting on a paper fund's week for its letter. Use only the "
          "facts given. Do not add any figure that is not in the facts, give no advice and make no forecast.")
FOOTER = (
    "Paper money only: no real order was placed. This letter is for education and research, is not investment "
    "advice, and past or simulated results say nothing about future returns. Data source for connected runs is EODHD APIs. "
    f"Ad · EODHD APIs plans (affiliate link) {SIGNUP}. The author may earn a commission "
    "if you subscribe.")


def facts(fund: Fund, lake: Lake, ledger: Ledger, journal: Journal, date: str) -> dict | None:
    """The week's figures, or None when the fund has no full week yet."""
    navs = [(d, v) for d, v in ledger.navs() if d <= date]
    if len(navs) <= WEEK:
        return None
    start, (end, value) = navs[-1 - WEEK][0], navs[-1]
    index = market.total_returns(lake, {fund.benchmark}, market.sessions(lake, end, WEEK + 1)).get(fund.benchmark)
    row = ledger.db.execute("SELECT cash, long, short FROM nav WHERE date = ?", (end,)).fetchone()
    trades, costs = ledger.db.execute(
        "SELECT sum(kind IN ('buy', 'sell')), -sum(CASE WHEN kind IN ('cost', 'tax') THEN cash ELSE 0 END) "
        "FROM entries WHERE date > ? AND date <= ?", (start, end)).fetchone()
    positions = ledger.db.execute(
        "SELECT code,sum(shares) FROM entries WHERE code != '' AND date <= ? GROUP BY code HAVING abs(sum(shares))>1e-9",
        (end,))
    holdings = sorted(((shares * (market.last_close(lake, code, end) or ("", 0.0))[1] / value, code)
                       for code, shares in positions), reverse=True)
    def asof(kind):
        return next((e for e in reversed(journal.entries()) if e["kind"] == kind and e["cycle"] <= end), None)
    decision, scale, frozen = asof("risk.decision"), asof("pod.scale"), asof("orders.frozen")
    mode = "Live paper" if frozen and frozen["body"]["mode"] == "live" else "Simulated"
    return {"fund": fund.name, "mode": mode, "currency": fund.market.currency, "from": start, "to": end, "value": value,
            "week": value / navs[-1 - WEEK][1] - 1, "since_start": value / navs[0][1] - 1, "start": navs[0][0],
            "index": index, "benchmark": fund.benchmark, "long": row[1] / value, "short": row[2] / value,
            "cash": row[0] / value, "positions": len(holdings), "trades": int(trades or 0), "costs": costs or 0.0,
            "top": [(code, weight) for weight, code in holdings[:5] if weight > 0],
            "brake": decision["body"]["brake"] if decision else "none",
            "scale": scale["body"]["scale"] if scale else 1.0}


def render(f: dict, comment: str = "") -> str:
    index = f"{f['index']:+.2%}" if f["index"] is not None else "not available"
    lines = [
        f"# Paper fund {f['fund'].upper()}: week to {f['to']}", "",
        f"{f['mode']} book, {f['currency']}. Week from {f['from']} to {f['to']}.", "",
        "| | |", "|---|---|",
        f"| Fund value | {f['value']:,.0f} {f['currency']} |",
        f"| Week | {f['week']:+.2%} |",
        f"| Index fund ({f['benchmark']}), same week | {index} |",
        f"| Since the start ({f['start']}) | {f['since_start']:+.2%} |",
        f"| Long book | {f['long']:.1%} of the fund |",
        f"| Hedge | {f['short']:.1%} |",
        f"| Cash | {f['cash']:.1%} |",
        f"| Positions | {f['positions']} |",
        f"| Trades this week | {f['trades']}, costing {f['costs']:,.0f} {f['currency']} |",
        f"| Exposure scale (trend and yield curve) | {f['scale']:.1f} |",
        f"| Drawdown brake | {f['brake']} |", "",
        "Largest holdings: " + (", ".join(f"{code} {weight:.1%}" for code, weight in f["top"]) or "none") + ".", ""]
    if comment:
        lines += [comment, ""]
    return "\n".join([*lines, "---", "", FOOTER, ""])


def comment(model: Model | None, f: dict, letter: str) -> str:
    """The model's comment, or nothing: dropped if it invents a figure or makes a promise."""
    if model is None:
        return ""
    try:
        text = " ".join(model.ask(SYSTEM, letter, max_tokens=200).split())
    except ModelError:
        return ""
    known = set(NUMBER.findall(letter))
    if not text or len(text) > 700 or BANNED.search(text) or not set(NUMBER.findall(text)) <= known or "<" in text:
        return ""
    return text


def draft(fund: Fund, lake: Lake, ledger: Ledger, journal: Journal, folder: Path, date: str,
          model: Model | None) -> dict | None:
    """Write the letter draft and return the body of the report.draft message."""
    figures = facts(fund, lake, ledger, journal, date)
    if figures is None:
        return None
    text = render(figures, comment(model, figures, render(figures)))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{figures['to']}.md"
    path.write_text(text)
    return {"file": path.name, "sha256": hashlib.sha256(text.encode()).hexdigest(), "week": figures["to"]}
