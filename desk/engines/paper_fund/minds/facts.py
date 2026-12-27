"""What each thinking desk is shown: numbers assembled by code from the lake, and the night's headlines."""
from __future__ import annotations

import re
import statistics
from pathlib import Path

from eodhd_lean_lake.client import Client

from .. import market, reference, snapshot
from ..config import Fund
from ..lake import Lake
from ..steward import _get
from ..text import analyst

PER_SYMBOL, SYMBOLS, TITLE, EXTRACT = 3, 5, 140, 140   # kept short: a small local model has a small context


def _pct(value: float) -> float:
    return round(100 * value, 2)


def _yield(lake: Lake, name: str, date: str) -> float | None:
    row = lake.db.execute("SELECT value FROM series WHERE name = ? AND date <= ? ORDER BY date DESC LIMIT 1",
                          (name, date)).fetchone() if name else None
    return row[0] if row else None


def macro(fund: Fund, lake: Lake, date: str, rule_scale: float) -> dict:
    """Index trend, volatility and yields, in per cent."""
    closes = market.closes(lake, fund.benchmark, date, 201)
    out: dict = {"date": date, "index_fund": fund.benchmark, "rule_based_exposure": rule_scale}
    if len(closes) >= 200:
        daily = [b / a - 1 for a, b in zip(closes[-21:], closes[-20:])]
        out.update({"index_vs_200_session_average_pct": _pct(closes[-1] / statistics.fmean(closes[-200:]) - 1),
                    "index_return_5_sessions_pct": _pct(closes[-1] / closes[-6] - 1),
                    "index_return_20_sessions_pct": _pct(closes[-1] / closes[-21] - 1),
                    "index_return_60_sessions_pct": _pct(closes[-1] / closes[-61] - 1),
                    "index_volatility_20_sessions_annual_pct": _pct(statistics.pstdev(daily) * 252 ** 0.5)})
    month_ago = (market.sessions(lake, date, 21) or [date])[0]
    for label, name in (("long_yield", fund.overlay.long_yield), ("short_yield", fund.overlay.short_yield)):
        now, before = _yield(lake, name, date), _yield(lake, name, month_ago)
        if now is not None:
            out[f"{label}_pct"] = round(now, 2)
            out[f"{label}_change_20_sessions"] = round(now - before, 2) if before is not None else None
    if "short_yield_pct" not in out or "long_yield_pct" not in out:
        out["curve_shape"] = "unavailable"
    return out


def basket_return(lake: Lake, weights: dict[str, float], window: list[str]) -> float | None:
    """Weighted total return of a basket over the window; None when it cannot be measured."""
    if len(window) < 2 or not weights:
        return None
    # A basket is a static forecast diagnostic. Unused slots earn zero in this diagnostic.
    held = {c: w for c, w in weights.items() if w > 0}
    if not held or market.untrusted(lake, window[0], window[-1]) & held.keys():
        return None
    returns = market.total_returns(lake, held, window, slack=0)
    if set(held) != set(returns):
        return None
    return sum(w * returns[c] for c, w in held.items())


def desk(fund: Fund, lake: Lake, date: str, pod: str, targets: dict[str, float], anchor: float) -> dict:
    """A strategy desk's own book: its size, its largest names and how it did against the index fund lately."""
    out: dict = {"date": date, "desk": pod, "names": len(targets), "anchor_share_of_long_book": anchor,
                 "largest": sorted(targets, key=lambda c: -targets[c])[:8]}
    for span in (5, 20):
        window = market.sessions(lake, date, span + 1)
        mine, index = basket_return(lake, targets, window), basket_return(lake, {fund.benchmark: 1.0}, window)
        if mine is not None and index is not None:
            out[f"book_minus_index_{span}_sessions_pct"] = _pct(mine - index)
    return out


def headlines(fund: Fund, lake: Lake, raw: Path, client: Client | None, date: str, watched: set[str]) -> dict:
    """Headlines on the index fund and on the watched shares that moved most. Untrusted text, cut short."""
    symbols = [fund.benchmark, *analyst.candidates(fund, lake, date, watched)[:SYMBOLS]]
    items: list[dict] = []
    for code in symbols:
        label = "news-" + re.sub(r"[^a-z0-9]", "-", code.lower())
        try:
            payload, _ = snapshot.take(raw, date, label, lambda c=code: _get(
                client, "news", s=f"{c}.{fund.market.exchange}", limit=analyst.ITEMS,
                **{"from": reference.shift(date, -3), "to": date}))
        except (ValueError, RuntimeError, OSError, AttributeError, TypeError):
            continue  # no key or no answer: this symbol has no headline tonight
        for record in (payload if isinstance(payload, list) else [])[:PER_SYMBOL]:
            if (isinstance(record, dict) and isinstance(record.get("title"), str)
                    and reference.shift(date, -3) <= str(record.get("date", ""))[:10] <= date):
                items.append({"id": f"N{len(items) + 1}", "about": code, "date": str(record.get("date", ""))[:10],
                              "title": record["title"][:TITLE], "text": str(record.get("content") or "")[:EXTRACT]})
    return {"date": date, "watched": sorted(symbols[1:]), "items": items}
