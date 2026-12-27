"""Raw vendor responses, kept unchanged: the fund's point-in-time archive.

A snapshot is written once and never overwritten. A re-run of the same day reads it back, so the
cycle is repeatable and costs no API units.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Callable

NAME = re.compile(r"[a-z][a-z0-9-]*")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def take(root: Path, date: str, name: str, fetch: Callable[[], Any],
         keep: Callable[[Any], bool] = lambda payload: True) -> tuple[Any, str]:
    """The payload for (date, name) and its SHA-256, fetched only when not already on disk.

    A fetched payload that `keep` refuses is returned but not archived, so it is fetched again next time.
    """
    if not DATE.fullmatch(date) or not NAME.fullmatch(name):
        raise ValueError("invalid snapshot date or name")
    path = root / date / f"{name}.json.gz"
    if path.exists():
        raw = gzip.decompress(path.read_bytes())
        return json.loads(raw), hashlib.sha256(raw).hexdigest()
    payload = fetch()
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    if not keep(payload):
        return payload, hashlib.sha256(raw).hexdigest()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(gzip.compress(raw, mtime=0))
    os.replace(tmp, path)
    return payload, hashlib.sha256(raw).hexdigest()
