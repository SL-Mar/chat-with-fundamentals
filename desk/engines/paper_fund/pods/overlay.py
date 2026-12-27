"""Macro overlay: how much of the long book stays exposed, from the index trend and the yield curve."""
from __future__ import annotations

from .. import market
from ..config import Fund
from ..lake import Lake
from .momentum import PodStop

TREND_BARS = 200
SCALES = {"all": 1.0, "some": 0.6, "none": 0.3}


def scale(fund: Fund, lake: Lake, date: str) -> dict:
    """Body of the pod.scale message. A condition that cannot be evaluated is left out, not guessed."""
    closes = market.closes(lake, fund.benchmark, date, TREND_BARS)
    trend = closes[-1] > sum(closes) / len(closes) if len(closes) == TREND_BARS else None
    if fund.experiment and trend is None:
        return {"scale": 0.0, "trend": None, "curve": None, "detail": {"warming": True, "bars": len(closes)}}
    long = market.series_at(lake, fund.overlay.long_yield, date) if fund.overlay.long_yield else None
    short = market.series_at(lake, fund.overlay.short_yield, date) if fund.overlay.short_yield else None
    curve = long > short if long is not None and short is not None else None
    known = [c for c in (trend, curve) if c is not None]
    if not known:
        raise PodStop("overlay: neither the trend nor the curve can be evaluated")
    level = "all" if all(known) else "some" if any(known) else "none"
    scale_value = 1.0 if fund.experiment in ("unhedged", "stable-unhedged") else SCALES[level]
    return {"scale": scale_value, "trend": trend, "curve": curve,
            "detail": {"close": closes[-1] if closes else None,
                       "average": round(sum(closes) / len(closes), 4) if closes else None,
                       "long_yield": long, "short_yield": short}}
