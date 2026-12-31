"""Fit on past returns and trade each selected setting through one continuous simulated ledger.

The selector is run at the last training close, before the next open. A switch can only
change new orders. Positions, costs, partial fills and drawdown state carry forward.
"""
from __future__ import annotations

import dataclasses
import hashlib
import math
import statistics
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import cycle, market
from .config import Fund, Section
from .desk.compliance import digest
from .desk.ledger import Ledger
from .journal import Journal
from .lake import Lake

TRAIN, TEST, YEAR = 126, 63, 252
RELEASE_AFTER = 20   # sessions in cash after the drawdown stop before the simulated owner releases it
BRAKES = ((0.05, 0.10), (0.08, 0.15))
MIXES = (1.0, 0.6, 0.3)


def grid(fund: Fund) -> dict[str, dict]:
    """The settings tried: the momentum share of the strategies, and the two drawdown thresholds."""
    total = fund.pods.momentum + fund.pods.earnings_drift
    mixes = MIXES if fund.pods.momentum > 0 and fund.pods.earnings_drift > 0 else (fund.pods.momentum / total,)
    return {f"mom{round(100 * mix)}-stop{round(100 * flat)}": {
        "momentum": round(total * mix, 6), "earnings_drift": round(total * (1 - mix), 6),
        "drawdown_half": half, "drawdown_flat": flat} for mix in mixes for half, flat in BRAKES}


def default(fund: Fund) -> str:
    total = fund.pods.momentum + fund.pods.earnings_drift
    return f"mom{round(100 * fund.pods.momentum / total)}-stop{round(100 * fund.limits.drawdown_flat)}"


def variant(fund: Fund, values: dict) -> Fund:
    def patch(section: Section) -> Section:
        return Section(tuple((k, values.get(k, v)) for k, v in section.values))
    return dataclasses.replace(fund, pods=patch(fund.pods), limits=patch(fund.limits),
                               digest=digest([fund.digest, values]))


def _path(state: Path, label: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=f"wf-{label}-", dir=state))


def _trade(state: Path, book: Path, days: list[str], initial: Fund,
           changes: dict[str, Fund]) -> dict[str, float]:
    journal = Journal(book / "journal.jsonl")
    flat, current = 0, initial
    for day in days:
        current = changes.get(day, current)
        result = cycle.simulate(current, state, day, day, book.name, journal=journal, rolling=True)
        if len(result) != 1 or result[0]["kind"] != "orders.frozen":
            raise ValueError(f"{book.name} incomplete on {day}: {result[-1]['body'] if result else 'no session'}")
        decision = journal.last("risk.decision")
        positions = journal.last("acct.nav")["body"]["positions"]
        flat = flat + 1 if decision["body"]["brake"] == "flat" and positions == 0 else 0
        if flat >= RELEASE_AFTER:
            cycle.owner(book, cycle.RELEASE, f"simulated release after {flat} sessions in cash", day, journal=journal)
            flat = 0
    journal.verify()
    ledger = Ledger(book / "ledger.sqlite")
    try:
        navs = ledger.navs()
        if [d for d, _ in navs] != days:
            raise ValueError("unexpected valuation dates")
        return {day: value / before - 1 for (_, before), (day, value) in zip(navs, navs[1:])}
    finally:
        ledger.close()


def _days(state, start, end):
    lake = Lake(state / "lake.sqlite")
    try:
        days = [d for d, in lake.db.execute(
            "SELECT date FROM sessions WHERE date BETWEEN ? AND ? ORDER BY date", (start, end))]
        if len(days) < 2:
            raise ValueError("at least two sessions are required")
        return days
    finally:
        lake.close()


def run(fund: Fund, state: Path, name: str, values: dict, start: str, end: str) -> dict[str, float]:
    """Always use a fresh book. A short repeat must never inherit days from a previous run."""
    return _trade(state, _path(state, name), _days(state, start, end), variant(fund, values), {})


def benchmark(fund: Fund, state: Path, days: list[str]) -> dict[str, float]:
    """Daily total return of the index fund (its dividends count when the lake holds them)."""
    lake = Lake(state / "lake.sqlite")
    try:
        first = market.sessions(lake, days[0], 2)[0]
        window = [first, *days] if first < days[0] else days
        return market.daily_returns(lake, [fund.benchmark], window).get(fund.benchmark, {})
    finally:
        lake.close()


def sharpe(returns: list[float]) -> float:
    spread = statistics.pstdev(returns) if len(returns) > 1 else 0.0
    return statistics.fmean(returns) / spread * YEAR ** 0.5 if spread > 0 else 0.0


def folds(days: list[str], test_start: str) -> list[tuple[list[str], list[str]]]:
    """(training sessions, test sessions) blocks: TEST sessions each, trained on the TRAIN sessions before."""
    first = next((i for i, day in enumerate(days) if day >= test_start), len(days))
    out = []
    for begin in range(first, len(days), TEST):
        if begin >= TRAIN:
            out.append((days[begin - TRAIN:begin], days[begin:begin + TEST]))
    return out


def stitch(returns: dict[str, dict[str, float]], days: list[str], test_start: str, fallback: str) -> tuple[dict[str, float], list[dict]]:
    """Diagnostic splice for selector tests only. Never report it as tradable performance."""
    if fallback not in returns or any(set(r) != set(days) for r in returns.values()):
        raise ValueError("incomplete or misaligned variant returns")
    series, choices = {}, []
    for train, test in folds(days, test_start):
        scores = {name: round(sharpe([r[day] for day in train]), 3) for name, r in returns.items()}
        best = max(scores, key=lambda name: (scores[name], name == fallback))
        chosen = best if scores[best] > scores.get(fallback, 0.0) else fallback
        series.update({day: returns[chosen][day] for day in test})
        choices.append({"train": [train[0], train[-1]], "test": [test[0], test[-1]], "chosen": chosen, "train_sharpe": scores})
    return series, choices


def measure(returns: dict[str, float], index: dict[str, float]) -> dict:
    """Return, risk and the comparison with the index fund over the days both have."""
    days = sorted(returns)
    if any(d not in index or not math.isfinite(index[d]) or not math.isfinite(returns[d]) for d in days):
        raise ValueError("missing or non-finite matched return")
    mine, theirs = [returns[d] for d in days], [index[d] for d in days]
    if len(days) < 3:
        return {"sessions": len(days)}

    def total(series: list[float]) -> float:
        value = 1.0
        for r in series:
            value *= 1 + r
        return value - 1

    def drawdown(series: list[float]) -> float:
        value = peak = 1.0
        worst = 0.0
        for r in series:
            value *= 1 + r
            peak = max(peak, value)
            worst = min(worst, value / peak - 1)
        return worst

    mean_x, mean_y = statistics.fmean(theirs), statistics.fmean(mine)
    var_x = sum((x - mean_x) ** 2 for x in theirs)
    beta = sum((x - mean_x) * (y - mean_y) for x, y in zip(theirs, mine)) / var_x if var_x else 0.0
    alpha = mean_y - beta * mean_x
    residual = [y - alpha - beta * x for x, y in zip(theirs, mine)]
    noise = (sum(e * e for e in residual) / (len(days) - 2)) ** 0.5
    active = [y - x for x, y in zip(theirs, mine)]
    intercept_se = noise * (1 / len(days) + mean_x**2 / var_x)**.5 if var_x else None
    return {"sessions": len(days), "from": days[0], "to": days[-1],
            "return": round(total(mine), 4), "index_return": round(total(theirs), 4),
            "excess": round(total(mine) - total(theirs), 4),
            "volatility": round(statistics.pstdev(mine) * YEAR ** 0.5, 4),
            "index_volatility": round(statistics.pstdev(theirs) * YEAR ** 0.5, 4),
            "sharpe": round(sharpe(mine), 2), "index_sharpe": round(sharpe(theirs), 2),
            "max_drawdown": round(drawdown(mine), 4), "index_max_drawdown": round(drawdown(theirs), 4),
            "beta": round(beta, 3), "alpha_annual": round(alpha * YEAR, 4),
            "alpha_t": round(alpha / intercept_se, 2) if intercept_se else None,
            "tracking_error": round(statistics.pstdev(active) * YEAR ** 0.5, 4),
            "information_ratio": round(sharpe(active), 2)}


def validate(fund: Fund, state: Path, start: str, test_start: str, end: str, returns: dict[str, dict[str, float]]) -> dict:
    """The whole assessment from the variants' daily returns."""
    sessions = _days(state, start, end)
    days = sessions[1:]
    index = benchmark(fund, state, days)
    base = default(fund)
    _, choices = stitch(returns, days, test_start, base)
    grid_values = grid(fund)
    changes = {c["train"][1]: variant(fund, grid_values[c["chosen"]]) for c in choices}
    tested = [d for d in days if d >= test_start]
    series, path = {}, None
    if choices:
        tested = [d for d in days if d >= choices[0]["test"][0]]
        path = _path(state, "selected")
        continuous = _trade(state, path, sessions, variant(fund, grid_values[base]), changes)
        series = {d: continuous[d] for d in tested}
    return {"fund": fund.name, "benchmark": fund.benchmark, "simulated_from": start, "test_from": test_start, "to": end,
            "execution": "continuous", "selected_book": path.name if path else None,
            "benchmark_type": "ETF proxy with available distributions",
            "default": base, "trials": len(returns), "train_sessions": TRAIN, "test_sessions": TEST,
            "release_after": RELEASE_AFTER, "choices": choices,
            "walk_forward": measure(series, index),
            "default_alone": measure({d: returns[base][d] for d in tested}, index),
            "variants": {name: measure({d: r[d] for d in tested}, index) for name, r in returns.items()},
            "series": {"days": sorted(series), "walk_forward": [series[d] for d in sorted(series)],
                       "default": [returns[base][d] for d in sorted(series)],
                       "index": [index[d] for d in sorted(series)]}}


def _one(job: tuple) -> tuple[str, dict[str, float]]:
    fund, state, name, values, start, end = job
    return name, run(fund, state, name, values, start, end)


def assess(fund: Fund, state: Path, start: str, test_start: str, end: str, workers: int = 6,
           *, output: Path | None = None) -> dict:
    """Run every variant (in parallel: each has its own book) and validate."""
    if fund.pods.momentum + fund.pods.earnings_drift <= 0:
        raise ValueError("walk-forward requires a strategy allocation")
    specs = grid(fund)
    base = default(fund)
    if base not in specs or any(abs(getattr(fund.pods if k in ("momentum","earnings_drift") else fund.limits, k)-v)>1e-8
                                for k,v in specs[base].items()):
        raise ValueError("default settings are outside this research grid")
    # Keep one immutable source snapshot for all training paths and the selected book.
    run_dir = _path(output or state, "assessment")
    original, snapshot = Lake(state / "lake.sqlite", readonly=True), Lake(run_dir / "lake.sqlite")
    try:
        original.db.backup(snapshot.db)
    finally:
        original.close()
        snapshot.close()
    with (run_dir / "lake.sqlite").open("rb") as src:
        sha = hashlib.file_digest(src, "sha256").hexdigest()
    jobs = [(fund, run_dir, name, values, start, end) for name, values in specs.items()]
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
        returns = dict(pool.map(_one, jobs))
    report = validate(fund, run_dir, start, test_start, end, returns)
    report.update(directory=run_dir.name, config=fund.digest, snapshot=sha)
    return report
