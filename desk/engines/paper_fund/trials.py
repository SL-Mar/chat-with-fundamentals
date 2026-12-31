"""A register of research trials: a hypothesis is written down, sealed, then run once.

Each line carries the hash of the line before it. A trial is declared with its full specification (rule,
parameters, dates, code and data fingerprints). Its result is accepted only for that exact specification and
only once. The bar a result must clear rises with the number of trials declared in the register, so trying
more rules makes each of them harder to pass.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import re
from pathlib import Path
from statistics import NormalDist

from .journal import GENESIS, line_hash

NAME = re.compile(r"[a-z][a-z0-9-]{1,39}")
ERROR_RATE = 0.05          # chance, over all declared trials together, of passing a rule that does nothing
FLOOR = 2.0                # a result never passes under two standard errors


class TrialError(ValueError):
    pass


def fingerprint(spec: dict) -> str:
    packed = json.dumps(spec, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(packed.encode()).hexdigest()


def bar(declared: int) -> float:
    """Standard errors a result needs, given the number of trials declared so far (Bonferroni, one-sided)."""
    return round(max(FLOOR, NormalDist().inv_cdf(1 - ERROR_RATE / max(declared, 1))), 3)


class Register:
    def __init__(self, path: Path):
        self.path = path

    def entries(self) -> list[dict]:
        """Every line, after checking the chain from the first one."""
        if not self.path.exists():
            return []
        entries, prev = [], GENESIS
        for number, line in enumerate(self.path.read_text().splitlines(), 1):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                raise TrialError(f"trial register line {number}: not JSON") from None
            if not isinstance(entry, dict) or entry.get("prev") != prev or entry.get("hash") != line_hash(entry):
                raise TrialError(f"trial register line {number}: chain broken")
            entries.append(entry)
            prev = entry["hash"]
        return entries

    def _append(self, kind: str, name: str, body: dict, check) -> dict:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+") as out:
            fcntl.flock(out, fcntl.LOCK_EX)
            known = self.entries()
            check(known)
            entry = {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "kind": kind,
                     "name": name, **body, "prev": known[-1]["hash"] if known else GENESIS}
            entry["hash"] = line_hash(entry)
            out.write(json.dumps(entry, sort_keys=True, allow_nan=False) + "\n")
        return entry

    def declare(self, name: str, spec: dict, why: str) -> dict:
        """Seal a hypothesis before it is run. The reason is the author's own words, kept with it."""
        if not NAME.fullmatch(name) or not 10 <= len(why) <= 500:
            raise TrialError("a trial needs a short lowercase name and a reason of 10 to 500 characters")

        def check(known: list[dict]) -> None:
            if any(e["name"] == name for e in known):
                raise TrialError(f"trial {name} is already declared")
            if any(e["kind"] == "declared" and e["sealed"] == fingerprint(spec) for e in known):
                raise TrialError("the same specification is already declared under another name")

        return self._append("declared", name, {"spec": spec, "sealed": fingerprint(spec), "why": why}, check)

    def record(self, name: str, spec: dict, outcome: dict) -> dict:
        """Keep the result of a declared trial: same specification, first run only."""
        def check(known: list[dict]) -> None:
            mine = [e for e in known if e["name"] == name]
            if not mine:
                raise TrialError(f"trial {name} was never declared")
            if len(mine) > 1:
                raise TrialError(f"trial {name} already has its result")
            if mine[0]["sealed"] != fingerprint(spec):
                raise TrialError(f"trial {name}: code, data or parameters changed since it was declared")

        return self._append("result", name, {"sealed": fingerprint(spec), "outcome": outcome}, check)

    def declared(self, name: str) -> dict:
        for entry in self.entries():
            if entry["name"] == name and entry["kind"] == "declared":
                return entry
        raise TrialError(f"trial {name} was never declared")

    def count(self) -> int:
        return sum(1 for e in self.entries() if e["kind"] == "declared")
