"""Bring your own model: any OpenAI-compatible chat endpoint (OpenRouter, a local Ollama, ...).

PAPER_FUND_LLM_URL    base URL, for example https://openrouter.ai/api/v1 or http://127.0.0.1:11434/v1
PAPER_FUND_LLM_MODEL  model name as the endpoint knows it
PAPER_FUND_LLM_KEY    your key (not needed for a local endpoint)
Without the first two the text desks stay off and the fund runs the same.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

LOCAL = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_BYTES = 2_000_000


class ModelError(RuntimeError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A provider change must never forward a bearer token or a private prompt."""

    def redirect_request(self, *args):
        return None


class Model:
    def __init__(self, url: str, name: str, key: str = "", opener: Callable | None = None):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("https", "http") or not parts.hostname:
            raise ModelError("PAPER_FUND_LLM_URL must be an http(s) URL")
        if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
            raise ModelError("Use a plain model base URL and put credentials in PAPER_FUND_LLM_KEY")
        if parts.scheme == "http" and parts.hostname not in LOCAL:
            raise ModelError("a remote model endpoint must use https (the key would travel in clear)")
        self.url, self.name, self._key, self._open = url.rstrip("/") + "/chat/completions", name, key, opener or urllib.request.build_opener(_NoRedirect).open

    @classmethod
    def ollama(cls, name: str) -> "Model":
        """Local-only JSON requests for the committee. Do not send provider credentials."""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}", name) or "cloud" in name.lower():
            raise ModelError("Specify an installed local model tag")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
        model = cls("http://127.0.0.1:11434", name, opener=opener.open)
        model.url = "http://127.0.0.1:11434/api/chat"
        return model

    @classmethod
    def from_env(cls) -> "Model | None":
        url, name = os.environ.get("PAPER_FUND_LLM_URL", "").strip(), os.environ.get("PAPER_FUND_LLM_MODEL", "").strip()
        return cls(url, name, os.environ.get("PAPER_FUND_LLM_KEY", "").strip()) if url and name else None

    def ask(self, system: str, user: str, max_tokens: int = 600) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        local = self.url == "http://127.0.0.1:11434/api/chat"
        if local:
            body = json.dumps(dict(model=self.name, messages=messages, stream=False, think=False, format="json",
                                   options=dict(num_predict=max_tokens, num_ctx=8192, temperature=0, seed=42)))
        else:
            body = json.dumps(dict(model=self.name, messages=messages, max_tokens=max_tokens, temperature=0))
        headers = {"Content-Type": "application/json", "User-Agent": "paper-fund"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        request = urllib.request.Request(self.url, data=body.encode(), headers=headers)  # noqa: S310 (scheme checked)
        try:
            with self._open(request, timeout=120) as response:
                answer = json.loads(response.read(MAX_BYTES))
            text = (answer if local else answer["choices"][0])["message"]["content"]
        except urllib.error.HTTPError as exc:
            raise ModelError(f"model endpoint: HTTP {exc.code}") from None
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            raise ModelError("model endpoint: no usable answer") from None
        if not isinstance(text, str):
            raise ModelError("model endpoint: no text")
        return text
