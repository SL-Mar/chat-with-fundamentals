"""Append-only, hash-chained journal: the only channel between desks.

One JSON object per line. Each line carries the hash of the line before it, so editing, dropping or
reordering an interior line is detected by verify(). Frozen heads are also pinned in the ledger. Desks never call each other: they read and append here.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import os
from contextlib import contextmanager
from copy import deepcopy
import re
from pathlib import Path
from typing import Callable, Iterable

from . import schemas

GENESIS = "0" * 64
CYCLE = re.compile(r"\d{4}-\d{2}-\d{2}")


class JournalError(RuntimeError):
    pass


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def line_hash(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    packed = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(packed.encode()).hexdigest()


@contextmanager
def writer(folder: Path):
    """Serialize a full cycle, including the gap between a SQLite commit and the JSONL appends."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".cycle.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _stamp(stat):
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class Journal:
    def __init__(self, path: Path, clock: Callable[[], dt.datetime] = _now):
        self.path, self.clock = path, clock
        self._seen: tuple = (None, [])
        self._verified = None

    def _read(self) -> list[dict]:
        with self.path.open() as src:
            return [json.loads(line) for line in src if line.strip()]

    def entries(self) -> list[dict]:
        """Every line, parsed once and read again only when the file has changed."""
        if not self.path.exists():
            return []
        stat = self.path.stat()
        if self._seen[0] != _stamp(stat):
            self._seen = (_stamp(stat), self._read())
        return self._seen[1]

    def find(self, cycle: str, kind: str) -> list[dict]:
        return [e for e in self.entries() if e["cycle"] == cycle and e["kind"] == kind]

    def last(self, kind: str, who: str = "") -> dict | None:
        """The latest message of a kind, optionally from one desk."""
        for entry in reversed(self.entries()):
            if entry["kind"] == kind and (not who or entry["who"] == who):
                return entry
        return None

    def append(self, *, who: str, kind: str, cycle: str, body: dict,
               inputs: Iterable[str] = (), data_asof: str = "",
               time_window: tuple[dt.datetime, dt.datetime] | None = None) -> dict:
        schemas.check(who, kind, body)
        if not CYCLE.fullmatch(cycle) or (data_asof and not CYCLE.fullmatch(data_asof)):
            raise JournalError("cycle and data_asof are dates, YYYY-MM-DD")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+") as out:
            fcntl.flock(out, fcntl.LOCK_EX)
            known = self.entries()
            trusted = self._verified == self._seen[0] or not known
            inputs = list(inputs)
            if missing := [i for i in inputs if not any(e["id"] == i for e in reversed(known))]:
                raise JournalError(f"unknown input message {missing[0]}")
            at = self.clock()
            if time_window and not (time_window[0] <= at < time_window[1]):
                raise JournalError("outside the live order window")
            entry = {"id": f"M-{len(known) + 1:06d}", "cycle": cycle,
                     "at": at.isoformat(timespec="seconds"), "who": who, "kind": kind,
                     "inputs": inputs, "data_asof": data_asof, "body": body,
                     "prev": known[-1]["hash"] if known else GENESIS}
            entry["hash"] = line_hash(entry)
            out.write(json.dumps(entry, sort_keys=True, allow_nan=False) + "\n")
            out.flush()
            if kind in {"orders.frozen", "acct.nav", "owner.decision"}:
                os.fsync(out.fileno())
            known.append(deepcopy(entry))
            self._seen = (_stamp(os.fstat(out.fileno())), known)
            if trusted:
                self._verified = self._seen[0]
        return entry

    def verify(self, *, incremental: bool = False) -> int:
        """Number of lines when the chain is intact; raises on the first broken line."""
        if incremental and self.path.exists() and self._verified == _stamp(self.path.stat()):
            return len(self._seen[1])
        prev = GENESIS
        try:
            entries = self._read() if self.path.exists() else []  # always from the file, never from memory
        except json.JSONDecodeError as exc:
            raise JournalError(f"line {exc.lineno}: not JSON") from None
        for number, entry in enumerate(entries, 1):
            if (not isinstance(entry, dict) or entry.get("id") != f"M-{number:06d}"
                    or entry.get("prev") != prev or entry.get("hash") != line_hash(entry)):
                raise JournalError(f"line {number}: chain broken")
            prev = entry["hash"]
        if self.path.exists():
            self._verified = _stamp(self.path.stat())
            self._seen = (self._verified, entries)
        return len(entries)
