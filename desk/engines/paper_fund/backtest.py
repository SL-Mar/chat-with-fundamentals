"""Translate a bounded research request into paired, isolated historical replays."""
from __future__ import annotations

import datetime as dt
from dataclasses import replace
import json
import math
import re
import sqlite3
import statistics
from pathlib import Path

from . import config, demo, experiment, floor, schemas, sessions
from .desk.backtester import Backtester
from .pods import allocation
from .desk.compliance import engine_hash
from .text.llm import Model, ModelError

LABELS = {
    "vix-confirmed": "Confirmed VIX", "rates-confirmed": "Confirmed VIX plus rates",
    "fixed-core": "Fixed low-beta mix", "vix-core": "VIX allocation", "rates-core": "VIX plus rates",
    "rules": "Rules", "stable": "Risk-adjusted momentum", "defensive": "Low volatility",
    "unhedged": "Full exposure", "stable-unhedged": "Risk-adjusted, full exposure",
    "contrarian": "Contrarian", "committee": "AI committee", "without-economist": "Without economist",
    "without-momentum": "Without momentum analyst", "without-earnings_drift": "Without earnings analyst",
}


def plan(request: str) -> list[str]:
    """A closed vocabulary keeps arbitrary instructions out of the simulator."""
    text = " ".join(request.lower().strip().rstrip(".?").split())
    omit = re.fullmatch(r"(?:remove|dismiss|without) (?:the )?(economist|momentum analyst|earnings analyst)", text)
    if omit:
        role = omit[1].replace(" analyst", "").replace("earnings", "earnings_drift")
        return ["rules", "committee", "without-" + role]
    text = text.removeprefix("compare ").removesuffix(" against rules")
    if text in ("allocation", "rates-core"):
        return ["rules", *allocation.ARMS]
    if text in allocation.CONFIRMED:
        sequence = ["rules", "fixed-core", "vix-core", "vix-confirmed"]
        return sequence + (["rates-confirmed"] if text == "rates-confirmed" else [])
    if text == "vix-core":
        return ["rules", "fixed-core", "vix-core"]
    arms = re.split(r",\s*(?:and )?| and | vs | versus ", text)
    if any(a not in (*experiment.ARMS, "committee") for a in arms):
        raise ValueError("use 'compare' with rules, stable, defensive, unhedged, stable-unhedged, contrarian "
                         "or committee, or 'remove the economist', 'remove the momentum analyst' "
                         "or 'remove the earnings analyst'")
    if any(a in allocation.CONTROL and a != "fixed-core" for a in arms):
        raise ValueError("request vix-core or allocation separately to include matched controls")
    result = list(dict.fromkeys(["rules", *arms]))
    if len(result) < 2:
        raise ValueError("choose a comparison with rules")
    return result


def _model(name: str) -> Model:
    try:
        return Model.ollama(name)
    except ModelError as exc:
        raise ValueError(str(exc)) from exc


def _trial(fund, source, arm, start, score, end, model, out, fingerprint):
    result = experiment.run(fund, source, arm, start, score, end, model=model, archive=out,
                            expected_hash=fingerprint)
    stats = result.pop("three_months")
    result.pop("ytd")
    values = [v for day, v, _ in result["path"] if day >= score]
    daily = [b / a - 1 for a, b in zip(values, values[1:])]
    stats["annual_volatility"] = statistics.stdev(daily) * math.sqrt(252) if len(daily) > 1 else None
    result.update(label=LABELS[arm], stats=stats)
    return result


def _compare(books: dict, score: str) -> tuple[list, list]:
    base = books["rules"]
    days = [d for d, _, _ in base["path"]]
    base_benchmark = base["benchmark"]
    index = [1.0]
    for date in days[1:]:
        index.append(index[-1] * (1 + base["benchmark"][date]))
    begin = days.index(score)
    for name, book in books.items():
        if [d for d, _, _ in book["path"]] != days or book.pop("benchmark") != base_benchmark:
            raise ValueError("trial dates or benchmark differ")
        control = "committee" if name.startswith("without-") else allocation.CONTROL.get(name, "rules")
        ref = books[control]
        stats = book["stats"]
        stats["control"] = control
        stats["delta"] = stats["return"] - ref["stats"]["return"]
        stats["vs_proxy"] = stats["return"] - (index[-1] / index[begin] - 1)
        stats["same_orders"] = book["order_hash"] == ref["order_hash"]
        # Fixed policies, continuous positions, no re-selection on the evaluation data.
        blocks = []
        for i in range(begin, len(days) - 1, 63):
            j = min(len(days) - 1, i + 63)
            a, b = book["path"], ref["path"]
            blocks.append({"from": days[i], "to": days[j], "sessions": j - i,
                           "delta": a[j][1] / a[i][1] - b[j][1] / b[i][1]})
        book["blocks"] = blocks
    return days, index


def _finding(books: dict, name: str) -> str:
    book = books[name]
    stats = book["stats"]
    reference = books[stats["control"]]
    if name.startswith("without-") and not books["committee"]["committee"]["views"][name[8:]]:
        return "The selected analyst gave no usable views in the full committee. Its contribution is untested."
    for candidate in (book, reference):
        if "committee" not in candidate:
            continue
        if not candidate["committee"]["calls"]:
            return f"{candidate['label']} had no usable CIO forecasts. The comparison is inconclusive."
        if not candidate["committee"]["active_sessions"]:
            return f"{candidate['label']} had no active stance. Allow at least 63 sessions for grading."
    control = reference["label"]
    if stats["same_orders"]:
        return f"{book['label']} and {control} sealed identical orders throughout this replay."
    if abs(stats["delta"]) < .00005:
        return f"{book['label']} and {control} finished within 0.01 percentage points with different orders."
    return (f"{book['label']} finished {abs(stats['delta']) * 100:.2f} percentage points "
            f"{'above' if stats['delta'] >= 0 else 'below'} {control} after costs.")


def run(request: str, out: Path, *, fund_file: Path | None = None, state: Path | None = None,
        start: str | None = None, end: str | None = None, score_from: str | None = None,
        local_model: str | None = None, requester: str = "owner", macro: Path | None = None, universe_rules: Path | None = None) -> dict:
    automatic = request.lower().strip() == "desk review"
    if requester not in schemas.REQUESTERS or (automatic and requester != "owner"):
        raise ValueError("use an authorised requester for explicit comparisons only")
    arms = ["rules"] if automatic else plan(request)
    if ("committee" in arms) != bool(local_model):
        raise ValueError("committee trials require --local-model and strategy trials omit it")
    model = _model(local_model) if local_model else None
    synthetic = fund_file is None
    if synthetic:
        if state or start or end:
            raise ValueError("the demo has a fixed calendar and its own data")
        calendar = ["2026-01-02"]
        for _ in range(359):
            calendar.append(sessions.following("us", calendar[-1]))
        start, end = calendar[-100], calendar[-1]
    elif not state or not start or not end or not (state / "lake.sqlite").is_file():
        raise ValueError("provide --state with a prepared lake.sqlite and both --start and --end")
    fund = None if synthetic else config.load(fund_file)
    market_key = "us" if synthetic else fund.market.key
    if "vix-core" in arms:
        if synthetic or not macro:
            raise ValueError("dynamic allocation requires a prepared fund and --macro")
        observations = allocation.load(macro, market_key, any(a.startswith("rates-") for a in arms))
        fund = replace(fund, macro=observations)
        day = start
        while day <= end:
            allocation.assess(arms[-1], market_key, day, observations)
            day = sessions.following(market_key, day)
    elif macro:
        raise ValueError("--macro requires vix-core or allocation")
    score = score_from or start
    if not start <= score < end or not sessions.trading(market_key, dt.date.fromisoformat(start)):
        raise ValueError("choose a trading start and a score date between start and the penultimate close")
    if out.exists():
        raise ValueError("choose a new --out directory for each comparison")
    out.mkdir(mode=0o700, parents=True)
    if synthetic:
        state = out
        fund_file = out / "fund.toml"
        fund_file.write_text(demo.FUND)
        demo.build(out, calendar, shocks=True)
        fund = config.load(fund_file)
    source = state / "lake.sqlite"
    rules = None
    if universe_rules:
        from . import feedback
        rules = feedback.validate_rules(feedback.read(universe_rules), fund, start, end)
        local = out / "selection.sqlite"
        feedback.snapshot(source, local, fund, rules, start, end)
        source = local
    try:
        books = {"rules": _trial(fund, source, "rules", start, score, end, None, out, None)}
        fingerprint = books["rules"]["source"]
        desk = Backtester(out, score, end)
        if automatic:
            desk.review()
        else:
            for arm in arms[1:]:
                desk.request(requester, arm)
        arms = ["rules", *desk.queue()]
        for arm in arms[1:]:
            books[arm] = _trial(fund, source, arm, start, score, end,
                                model if arm in experiment.COMMITTEES else None, out, fingerprint)
    except sqlite3.Error as exc:
        raise ValueError("cannot read the prepared snapshot or trial ledger") from exc
    days, index = _compare(books, score)
    for name in arms[1:]:
        books[name]["finding"] = _finding(books, name)
    desk.publish(books)
    report = dict(synthetic=synthetic, days=days, score=score, books=books, proxy=fund.benchmark, index=index,
                  market=fund.market.key, config=fund.digest, snapshot=fingerprint, engine=engine_hash(),
                  finding=books[arms[-1]]["finding"])
    if rules:
        report["universe_rules"] = rules
    data = json.dumps(report, allow_nan=False, separators=(",", ":"))
    template = Path(__file__).with_name("backtest.html").read_text(encoding="utf-8")
    (out / "report.json").write_text(data + "\n", encoding="utf-8")
    page = template.replace("__REPORT__", data.replace("<", "\\u003c"))
    replay = floor.render(fund, desk.journal.entries(), "demo" if synthetic else "simulated",
                          dict(zip(days, index)), report=page)
    (out / "floor.html").write_text(replay, encoding="utf-8")
    (out / "report.html").write_text(page, encoding="utf-8")
    return report
