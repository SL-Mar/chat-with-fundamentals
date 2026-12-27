"""Paper and research allocations. Inputs are complete dated snapshots, never a continuous futures price."""
from __future__ import annotations

import csv
import datetime as dt
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .. import sessions

MODES = ("fixed", "dynamic", "ai")
ARMS = ("fixed-core", "vix-core", "rates-core")
CONFIRMED = ("vix-confirmed", "rates-confirmed")
CONTROL = {"fixed-core": "rules", "vix-core": "fixed-core", "rates-core": "vix-core",
           "vix-confirmed": "fixed-core", "rates-confirmed": "vix-confirmed"}
CONFIRMATIONS = 3
# Percent of the strategy budget. Unimplemented intraday orders stay in cash.
BUDGETS = {"risk-on": (30, 40, 25, 5), "neutral": (50, 25, 15, 10),
           "risk-off": (65, 10, 5, 20), "crisis": (40, 0, 0, 60)}
FIELDS = "date available_at vix vx1_expiry vx1 vx2_expiry vx2".split()
RATES = "rate first_quarter q1 q2 q3 q4 q5 q6".split()


@dataclass(frozen=True)
class Snapshot:
    date: str
    available_at: str
    vix: float
    front_date: str
    front: float
    next_date: str
    second: float
    rate: str = ""
    quarter: int = 0
    prices: tuple[float, ...] = ()


def first_quarter(day: dt.date) -> int:
    """Serial number of the first quarterly IMM period starting strictly after this day."""
    month = 3 * ((day.month + 2) // 3)
    mid = day.replace(month=month, day=15)
    start = mid + dt.timedelta(days=(2 - mid.weekday()) % 7)
    return 4 * day.year + month // 3 - 1 + int(day >= start)


def load(path: Path, market: str, rates: bool) -> tuple[Snapshot, ...]:
    with path.open(encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src)
        if reader.fieldnames not in (FIELDS, FIELDS + RATES) or (rates and reader.fieldnames == FIELDS):
            raise ValueError("invalid macro columns or missing rates chain")
        rows = []
        for r in reader:
            if None in r or not all(r.values()):
                raise ValueError("incomplete macro observation")
            day, front, second = (dt.date.fromisoformat(r[k]) for k in ("date", "vx1_expiry", "vx2_expiry"))
            at = dt.datetime.fromisoformat(r["available_at"])
            # Regular monthly VX contracts only, consecutively dated and unexpired on the observation.
            if (not day < front < second or (front - day).days > 36
                    or (second.year - front.year) * 12 + second.month - front.month != 1
                    or not all(d.weekday() in (1, 2) and 13 <= d.day <= 23 for d in (front, second))):
                raise ValueError("invalid monthly VIX futures dates")
            if at.tzinfo is None or at < sessions.window("us", day.isoformat())[0]:
                raise ValueError("macro timestamp must include timezone and follow the US close")
            if rows and (rows[-1].date >= day.isoformat() or dt.datetime.fromisoformat(rows[-1].available_at) >= at):
                raise ValueError("macro observations must be unique and chronological")
            vix, vx1, vx2 = (float(r[k]) for k in ("vix", "vx1", "vx2"))
            if not all(0 < v < 1000 for v in (vix, vx1, vx2)):
                raise ValueError("invalid volatility observation")
            prices = ()
            quarter = first_quarter(day)
            if "rate" in r:
                prices = tuple(float(r[k]) for k in RATES[2:])
                if (r["rate"] != {"us": "SOFR", "fr": "ESTR"}[market]
                        or r["first_quarter"] != f"{quarter // 4}-{3 * (quarter % 4 + 1):02d}"
                        or not all(50 < v < 120 for v in prices)):
                    raise ValueError("wrong rates market, quarter or futures price")
            rows.append(Snapshot(day.isoformat(), at.isoformat(), vix, front.isoformat(), vx1,
                                 second.isoformat(), vx2, r.get("rate", ""), quarter, prices))
    if not rows:
        raise ValueError("empty macro file")
    return tuple(rows)


def prior_us(day: dt.date, count: int) -> str:
    while count:
        day -= dt.timedelta(days=1)
        if sessions.trading("us", day):
            count -= 1
    return day.isoformat()


def slopes(prices: tuple[float, ...]) -> tuple[float, float]:
    # The implied rate in percent is 100 minus the contract price.
    return (round((prices[0] - prices[1]) * 100, 6), round((prices[1] - prices[4]) * 100, 6))


def confirm(raw: str, observed: str, previous: dict | None) -> tuple[str, int]:
    """Count distinct US closes, even when two local sessions share one observation."""
    if previous is None:
        return raw, 1
    last = previous["signals"]["observed"]
    if observed < last or (observed == last and raw != previous["raw"]):
        raise ValueError("out-of-order or revised observation")
    if observed == last:
        return previous["regime"], previous["streak"]
    streak = min(CONFIRMATIONS, previous["streak"] + 1) if previous["raw"] == raw else 1
    return (raw if raw == "crisis" or streak >= CONFIRMATIONS else previous["regime"]), streak


def assess(arm: str, market: str, date: str, observations: tuple[Snapshot, ...],
           previous: dict | None = None) -> dict:
    """Only the preceding US session is usable. Never backfill missing observations."""
    detail = {}
    regime = "neutral"
    if arm not in CONTROL:
        raise ValueError("unknown allocation policy")
    if arm != "fixed-core":
        cutoff = sessions.window(market, date)[0]
        prior = prior_us(dt.date.fromisoformat(date), 1)
        rows = {r.date: r for r in observations if r.date <= prior and dt.datetime.fromisoformat(r.available_at) <= cutoff}
        if prior not in rows:
            raise ValueError(f"{date} requires published VIX data for {prior}")
        row = rows[prior]
        slope = round(row.second / row.front - 1, 10)
        detail.update(observed=prior, available_at=row.available_at, vix=row.vix, vx_slope=slope,
                      vx1=[row.front_date, row.front], vx2=[row.next_date, row.second])
        stressed = row.vix >= 25 or slope < 0
        if row.vix >= 35 or slope <= -.10:
            regime = "crisis"
        elif stressed:
            regime = "risk-off"
        elif row.vix < 18 and slope >= .03:
            regime = "risk-on"
        if arm in ("rates-core", "rates-confirmed"):
            past = rows.get(prior_us(dt.date.fromisoformat(prior), 5))
            if not past or not row.prices or not past.prices:
                raise ValueError(f"{date} requires current and five-session rates history")
            offset = row.quarter - past.quarter
            if offset not in (0, 1):
                raise ValueError("cannot match quarterly contracts")
            near, far = slopes(row.prices)
            old_near, old_far = slopes(past.prices[offset:])
            changes = [round(near - old_near, 6), round(far - old_far, 6)]
            # A large reshaping in either direction adds one stress level. Inversion alone does not.
            shock = max(map(abs, changes)) >= 15
            detail.update(rate=row.rate, comparison=past.date, slopes_bp=[near, far],
                          changes_bp=changes, shock=shock)
            if shock:
                regime = {"risk-on": "neutral", "neutral": "risk-off",
                          "risk-off": "crisis", "crisis": "crisis"}[regime]
    confirmation = {}
    if arm in CONFIRMED:
        raw = regime
        regime, streak = confirm(raw, detail["observed"], previous)
        confirmation = {"raw": raw, "streak": streak}
    low, momentum, breakout, cash = BUDGETS[regime]
    return dict(regime=regime, low_beta=low / 100, momentum=momentum / 100,
                breakout_reserve=breakout / 100, cash=cash / 100, signals=detail, **confirmation)


def configure(fund, profile, args, model):
    """Select a paper policy before intake. An old profile retains the original fund."""
    saved = (profile or {}).get("allocation")
    if saved and args.allocation and saved != args.allocation:
        raise ValueError("Conflicting allocation modes in the desk profile and command")
    mode = args.allocation or saved
    if not mode and profile and any(a["trigger"] == "allocation" for a in profile["agents"]):
        raise ValueError("An allocation review requires a strategy allocation mode")
    if mode not in ("dynamic", "ai"):
        if args.macro or args.vix_only:
            raise ValueError("--macro and --vix-only require dynamic or ai allocation")
        if not mode:
            return fund
    if args.desk == "default":
        profile["allocation"] = mode
        for agent in profile["agents"]:
            if agent["trigger"] == "cut":
                agent.update(name="Allocation review", trigger="allocation", test="policy")
    if mode != "ai" and (args.minds or args.local_model):
        raise ValueError("Fixed and dynamic allocation use rules. Select ai for CIO adjustments.")
    if mode == "ai" and not model:
        raise ValueError("AI allocation requires --local-model or a configured --minds endpoint")
    rows = ()
    if mode != "fixed":
        if not args.macro:
            raise ValueError("Dynamic and AI allocation require a dated --macro CSV")
        try:
            rows = load(args.macro, fund.market.key, rates=not args.vix_only)
        except (OSError, csv.Error) as exc:
            raise ValueError("Cannot read --macro CSV") from exc
    return replace(fund, macro=rows, allocation=mode, vix_only=args.vix_only)


def paper_arm(fund):
    if fund.allocation not in MODES:
        raise ValueError("Unknown paper allocation")
    if fund.allocation == "fixed":
        return "fixed-core"
    return "vix-confirmed" if fund.vix_only else "rates-confirmed"


def paper_plan(fund, date, previous, journal):
    """Keep the original observations used in decisions immutable across daily CSV refreshes."""
    from ..desk.compliance import digest

    arm = paper_arm(fund)
    plan = assess(arm, fund.market.key, date, fund.macro, previous)
    plan.update(mode=fund.allocation, policy=arm)
    signals = plan["signals"]
    if signals:
        used = {signals["observed"], signals.get("comparison")}
        observations = [asdict(r) | {"prices": list(r.prices)} for r in fund.macro if r.date in used]
        hashes = {r["date"]: digest(r) for r in observations}
        for entry in journal.entries():
            if entry["kind"] == "pod.scale":
                earlier = entry["body"]["detail"].get("allocation", {}).get("hashes", {})
                if any(d in earlier and earlier[d] != h for d, h in hashes.items()):
                    raise ValueError("Previously used macro observation changed")
        plan.update(hashes=hashes, observations=observations)
    return plan


def applied(plan, gross, share=None, status="rules"):
    """Reserve and cash are locked. Tilt only the funded equity mix."""
    equity = round(plan["low_beta"] + plan["momentum"], 8)
    momentum = plan["momentum"] if share is None else round(equity * share, 8)
    low = round(equity - momentum, 8)
    return dict(mode=plan["mode"], regime=plan["regime"], low_beta=low, momentum=momentum,
                cash=plan["cash"], breakout_reserve=plan["breakout_reserve"],
                tilt=round(momentum - plan["momentum"], 8), gross=gross, status=status)


def tilt_limits(plan):
    """Maximum five points of strategy capital, preserving at least 30% low beta."""
    base = plan["momentum"]
    up = 0 if plan["regime"] in ("risk-off", "crisis") else min(.05, plan["low_beta"] - .30)
    return round(max(0., base - .05), 8), round(base + up, 8)
