"""Minimal EODHD client: key from the environment, an API-unit budget, no key in errors or logs."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

BASE = "https://eodhd.com/api/"
SIGNUP = "https://eodhd.com/pricing?via=slmar"
# EODHD bills some endpoints at more than one unit per request.
COST = {"eod-bulk-last-day": 100, "fundamentals": 10}
MAX_BYTES = 80_000_000


class MissingKey(RuntimeError):
    def __init__(self) -> None:
        super().__init__(
            "Set EODHD_API_TOKEN to your EODHD API key. No key yet? Get one at "
            f"{SIGNUP} (affiliate link: the author earns a commission if you subscribe)."
        )


class KeyRefused(RuntimeError):
    pass


class BudgetExceeded(RuntimeError):
    pass


class Client:
    def __init__(self, token: str, budget: int = 10_000, opener: Callable = urllib.request.urlopen):
        if not token:
            raise MissingKey()
        self._token, self.budget, self.used, self._open = token, budget, 0, opener

    @classmethod
    def from_env(cls, budget: int = 10_000) -> "Client":
        return cls(os.environ.get("EODHD_API_TOKEN", "").strip(), budget)

    def get(self, path: str, **params: Any) -> Any:
        endpoint = path.split("/", 1)[0]
        cost = COST.get(endpoint, 1)
        if self.used + cost > self.budget:
            raise BudgetExceeded(f"API budget of {self.budget} units reached.")
        self.used += cost
        query = urllib.parse.urlencode({**params, "api_token": self._token, "fmt": "json"})
        request = urllib.request.Request(f"{BASE}{urllib.parse.quote(path, safe='/._-')}?{query}",
                                         headers={"User-Agent": "eodhd-lean-lake"})
        for attempt in range(3):
            try:
                with self._open(request, timeout=60) as response:
                    raw = response.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    raise ValueError(f"{endpoint}: response too large")
                return json.loads(raw)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise KeyRefused(f"EODHD refused the key (HTTP {e.code}). Check EODHD_API_TOKEN and your plan.") from None
                if (e.code == 429 or e.code >= 500) and attempt < 2:
                    time.sleep(3 * (attempt + 1))
                    continue
                raise ValueError(f"{endpoint}: HTTP {e.code}") from None
            except json.JSONDecodeError:
                raise ValueError(f"{endpoint}: invalid JSON") from None
            except OSError:
                if attempt < 2:
                    time.sleep(3 * (attempt + 1))
                    continue
                raise ValueError(f"{endpoint}: network error") from None
        raise ValueError(f"{endpoint}: unavailable")
