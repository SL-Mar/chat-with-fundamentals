"""One bounded research queue in an isolated copy of the rules replay. No order writer."""
from __future__ import annotations

import math
import shutil
from pathlib import Path

from .. import schemas
from ..journal import Journal

QUESTIONS = {
    "vix-confirmed": "Does waiting for three matching signals improve on fixed weights?",
    "rates-confirmed": "Does adding the rates signal help when ordinary changes require confirmation?",
    "fixed-core": "How does a permanent low-beta allocation compare with the current rules?",
    "vix-core": "Does varying the allocation with the VIX level and futures slope improve on fixed weights?",
    "rates-core": "Does adding quarterly interest-rate futures improve on the VIX allocation?",
    "stable": "Would ranking momentum by return per unit of volatility improve the result?",
    "defensive": "Would selecting low volatility shares reduce the worst drawdown?",
    "contrarian": "What if the momentum basket bought the weakest shares instead of the strongest?",
    "unhedged": "What would full exposure have earned without the index hedge?",
    "stable-unhedged": "How would risk-adjusted momentum perform at full exposure?",
    "committee": "Did the committee improve on the fixed rules after costs?",
    "without-economist": "What changed when the economist was absent?",
    "without-momentum": "What changed without the momentum analyst's views?",
    "without-earnings_drift": "What changed without the earnings analyst's views?",
}


class Backtester:
    def __init__(self, out: Path, score: str, end: str):
        path = out / "research" / "journal.jsonl"
        path.parent.mkdir()
        shutil.copyfile(out / "rules" / "journal.jsonl", path)
        self.journal = Journal(path)
        self.journal.verify()
        frozen = self.journal.last("orders.frozen")
        if not frozen or frozen["cycle"] != end or frozen["body"]["mode"] != "simulated":
            raise ValueError("research requires a complete simulated rules book")
        self.score, self.end = score, end

    @classmethod
    def attached(cls, journal, start, sealed):
        if sealed["kind"] != "orders.frozen" or sealed != journal.last("orders.frozen"):
            raise ValueError("Research must follow a completed close")
        obj = cls.__new__(cls)
        obj.journal, obj.score, obj.end = journal, start, sealed["cycle"]
        return obj

    def send(self, who, kind, body, inputs):
        return self.journal.append(who=who, kind=kind, body=body, cycle=self.end,
                                   data_asof=self.end, inputs=inputs)

    def request(self, who: str, arm: str, *, signal: dict | None = None) -> None:
        if who not in schemas.REQUESTERS or arm not in QUESTIONS:
            raise ValueError("unsupported desk or research question")
        pending = self.journal.find(self.end, "research.request")
        if any(e["who"] == who and e["body"]["arm"] == arm for e in pending):
            return
        if sum(e["who"] == who for e in pending) >= 6 or len(pending) >= 12:
            raise ValueError("research request budget exhausted")
        if signal and (signal["who"] != who or signal["cycle"] > self.end):
            raise ValueError("invalid desk evidence")
        origin = "Desk rule triggered by the replay" if signal else "Requested by operator"
        self.send(who, "research.request", {"arm": arm, "question": QUESTIONS[arm], "origin": origin,
                                         "score": self.score, "end": self.end}, [signal["id"]] if signal else [])

    def review(self) -> None:
        """Post-close desk policies. Each question cites the desk's own latest relevant message."""
        for who, kind, arm, check in (
            ("risk", "risk.decision", "defensive", lambda b: b["drawdown"] < 0),
            ("pm", "pm.book", "stable", lambda b: bool(b["orders"])),
            ("pod.momentum", "pod.targets", "contrarian", lambda b: b["targets"] and b["detail"]["rebalanced"]),
            ("pod.overlay", "pod.scale", "unhedged", lambda b: b["scale"] < 1),
        ):
            signal = next((e for e in reversed(self.journal.entries()) if e["who"] == who and e["kind"] == kind
                           and self.score <= e["cycle"] <= self.end and check(e["body"])), None)
            if signal:
                self.request(who, arm, signal=signal)

    def queue(self) -> list[str]:
        questions = self.journal.find(self.end, "research.request")
        if not questions:
            raise ValueError("no desk requested a comparison in this period")
        return list(dict.fromkeys(q["body"]["arm"] for q in questions))

    def publish(self, books: dict) -> None:
        """Check matched contributions, then route the finding to each requester and the CIO inbox."""
        for item in self.journal.find(self.end, "research.request"):
            arm = item["body"]["arm"]
            book = books[arm]
            stats = book["stats"]
            ref = books[stats["control"]]
            if (book["source"] != ref["source"] or stats["sessions"] != ref["stats"]["sessions"]
                    or not math.isclose(sum(stats["contribution"].values()), stats["return"], abs_tol=1e-7)):
                raise ValueError("research evidence does not reconcile")
            finding = book["finding"]
            if arm == "defensive":
                finding = (f"Maximum drawdown was {stats['max_drawdown']:.2%} versus "
                           f"{ref['stats']['max_drawdown']:.2%} under the rules. {finding}")
            result = self.send("backtester", "research.result", {
                "arm": arm, "finding": finding, "control": ref["label"], "return": stats["return"],
                "delta": stats["delta"], "drawdown": stats["max_drawdown"], "sessions": stats["sessions"],
                "snapshot": book["source"], "orders": book["order_hash"]}, [item["id"]])
            for who in dict.fromkeys((item["who"], "cio")):
                self.send(who, "research.received", {"arm": arm,
                          "receipt": f"{book['label']} delivered to this inbox. No portfolio change."}, [result["id"]])
        self.journal.verify()
