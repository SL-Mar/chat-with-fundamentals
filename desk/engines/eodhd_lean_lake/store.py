"""Raw EODHD responses kept on disk, so a run can resume and a rebuild costs no API units.

Layout under <raw>/:
  lists/<EXCHANGE>.active.json, lists/<EXCHANGE>.delisted.json   exchange symbol lists
  <CODE>.eod.json, <CODE>.splits.json, <CODE>.div.json           full history per code
each holding {"status": 200, "data": [...], "fetched_utc": "..."}. Histories are fetched
whole (no start date), so one cache serves any later --start. Files are written atomically.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Any

from .client import Client, MissingKey

KINDS = ("eod", "splits", "div")


def safe(code: str) -> str:
    return code.replace("/", "_SLASH_").replace(" ", "_SP_") or "_EMPTY_"


class RawStore:
    def __init__(self, root: Path, client: Client | None):
        self.root, self.client = root, client

    def _cached(self, path: Path, fetch) -> Any:
        if path.exists():
            body = json.loads(path.read_text())
            if isinstance(body, dict):
                return body.get("data") if body.get("status", 200) == 200 else []  # a cached error is no data
            return body
        if self.client is None:
            raise MissingKey()  # not cached: a download is needed
        data = fetch()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".tmp{os.getpid()}")
        tmp.write_text(json.dumps({"status": 200, "data": data,
                                   "fetched_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}))
        os.replace(tmp, path)
        return data

    def listing(self, exchange: str, delisted: bool) -> list:
        kind = "delisted" if delisted else "active"
        params = {"delisted": 1} if delisted else {}
        rows = self._cached(self.root / "lists" / f"{exchange}.{kind}.json",
                            lambda: self.client.get(f"exchange-symbol-list/{exchange}", **params))
        return rows if isinstance(rows, list) else []

    def history(self, code: str, exchange: str, kind: str) -> Any:
        assert kind in KINDS
        return self._cached(self.root / f"{safe(code)}.{kind}.json",
                            lambda: self.client.get(f"{kind}/{code}.{exchange}", **({"period": "d", "order": "a"} if kind == "eod" else {})))
