"""Momentum pod: hold the best fifth of the universe by 12-month return skipping the last month."""
from __future__ import annotations

from statistics import covariance, pstdev, variance

from .. import market
from ..config import Fund
from ..lake import Lake

LOOKBACK, SKIP = 252, 21     # sessions
HOLD, KEEP = 0.20, 0.30      # part of the universe held; a held share stays while inside this part


class PodStop(RuntimeError):
    pass


def targets(fund: Fund, lake: Lake, date: str, previous: dict | None, *, low_beta: bool = False) -> dict:
    """Body of the pod.targets message. Rebalances on the first session of a month, otherwise carries."""
    pod = "low_beta" if low_beta else "momentum"
    window = market.sessions(lake, date, LOOKBACK + 1)
    new_month = len(window) > 1 and window[-2][:7] != date[:7]
    if previous is not None and not new_month:
        return {"pod": pod, "targets": previous["targets"], "detail": {"rebalanced": False}}
    if len(window) <= LOOKBACK:
        raise PodStop(f"momentum needs {LOOKBACK + 1} sessions, {len(window)} stored")
    members, today = lake.universe(date[:7]), market.day(lake, date)
    span = window[:LOOKBACK - SKIP + 1]
    doubtful = market.untrusted(lake, span[0], date) & members.keys()
    returns = market.total_returns(lake, members.keys() - doubtful, span)
    scores = returns
    ranking = "return"
    if fund.experiment == "contrarian":
        scores = {code: -value for code, value in returns.items()}
        ranking = "lowest return"
    if fund.experiment in ("stable", "stable-unhedged", "defensive"):
        defensive = fund.experiment == "defensive"
        ranking = "lowest volatility" if defensive else "return / volatility"
        observations = market.daily_returns(lake, returns, span)
        scores = {}
        for code, values in observations.items():
            if len(values) >= 200 and (vol := pstdev(values.values())) > 0:
                scores[code] = -vol if defensive else returns[code] / vol
    if low_beta:
        ranking = "lowest nonnegative beta over 126 sessions"
        daily = market.daily_returns(lake, set(returns) | {fund.benchmark}, window[-127:])
        index = daily.get(fund.benchmark, {})
        if len(index) != 126:
            raise PodStop("low beta needs 126 benchmark returns")
        scores = {}
        for code in sorted(returns):
            obs = daily.get(code, {})
            days = sorted(obs.keys() & index.keys())
            if len(days) < 100:
                continue
            x = [index[d] for d in days]
            if (var := variance(x)) > 0:
                beta = covariance(x, [obs[d] for d in days]) / var
                if beta >= 0:
                    scores[code] = -beta
    ranked = sorted((c for c in scores if c in today and today[c].close >= fund.universe.min_price),
                    key=lambda c: (-scores[c], c))
    rank = {code: place for place, code in enumerate(ranked, 1)}
    count, keep = round(HOLD * len(members)), round(KEEP * len(members))
    held = [c for c in (previous or {}).get("targets", {}) if rank.get(c, keep + 1) <= keep]
    chosen = (held + [c for c in ranked if c not in set(held)])[:count]
    if low_beta and not chosen:
        raise PodStop("no eligible low-beta shares")
    weight = round(1 / count, 6) if count else 0.0
    return {"pod": pod, "targets": {c: weight for c in sorted(chosen)},
            "detail": {"rebalanced": True, "ranked": len(ranked), "kept": len(held), "untrusted": len(doubtful),
                       "ranking": ranking,
                       **({"beta": {c: -scores[c] for c in sorted(chosen)}} if low_beta else {}),
                       "signals": {c: [round(returns[c], 4), rank[c]] for c in sorted(chosen)}}}
