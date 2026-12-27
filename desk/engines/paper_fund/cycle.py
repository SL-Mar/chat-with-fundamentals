"""The daily cycle: a fixed sequence of desks. A stop before the freeze means nothing trades."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from eodhd_lean_lake.client import Client

from . import feedback, floor, market, reference, sessions, steward, universe
from . import seed as seeding
from .config import Fund, Section
from .desk import accounting, compliance, pm, risk, settlement
from .desk.ledger import Ledger
from .journal import Journal, JournalError, writer
from .lake import Lake
from .pods import allocation, earnings_drift, momentum, overlay
from .text import analyst, reporter
from .minds import committee
from .text.llm import Model
from . import page as status

PODS = (("momentum", momentum), ("earnings_drift", earnings_drift))
RELEASE = "release brake"
OWNER_DECISIONS = frozenset({RELEASE})
STOPS = (accounting.AccountingStop, momentum.PodStop, universe.NotEnoughHistory)


class Stop(RuntimeError):
    def __init__(self, desk: str, reason: str):
        super().__init__(reason)
        self.desk = desk


def intake(fund: Fund, state: Path, client: Client | None, date: str, *, backfill: bool = False,
           journal: Journal | None = None) -> dict:
    """The steward's part of one session: fetch, gate, store. A stored session is not redone."""
    journal = journal or Journal(state / "journal.jsonl")
    if done := journal.find(date, "data.event"):
        return done[-1]
    lake = Lake(state / "lake.sqlite")
    try:
        body = steward.intake(fund, lake, state / "raw", client, date, backfill)
    except steward.GateStop as stop:
        return journal.append(who="cycle", kind="cycle.skipped", cycle=date, body={"reason": str(stop)})
    finally:
        lake.close()
    return journal.append(who="steward", kind="data.event", cycle=date, body=body, data_asof=date)


def _brake_memory(journal: Journal) -> tuple[str, str]:
    """The brake left by the last decision, and the date from which the peak counts (the last release)."""
    last, release = journal.last("risk.decision"), journal.last("owner.decision")
    released = release is not None and release["body"]["decision"] == RELEASE
    since = release["cycle"] if released else ""
    if last is None or (released and release["id"] > last["id"]):
        return "none", since
    return last["body"]["brake"], since


def decide(fund: Fund, lake: Lake, journal: Journal, ledger: Ledger, raw: Path, date: str, data: dict, *,
           live: bool, client: Client | None = None, model: Model | None = None, minds: bool = False, rolling: bool = False, shared: dict | None = None, desk=None) -> dict:
    """Everything after the data: settle, universe, pods, notes, committee, book, risk, compliance, freeze."""
    if fund.primary_mandates and (not live or journal.path.parent != raw.parent):
        raise ValueError("Primary mandates require the primary paper cycle")
    if live and fund.experiment:
        raise ValueError("experimental policies are offline only")
    frozen = settlement.check_head(fund, journal, ledger, live)
    policy = compliance.policy(fund, minds, model)
    if fund.primary_mandates:
        policy["primary_mandates"] = True
    if desk and desk.get("allocation", fund.allocation) != fund.allocation:
        raise ValueError("The configured allocation must match the desk profile")
    if fund.allocation:
        if fund.experiment or (model is not None and fund.allocation != "ai"):
            raise ValueError("Incompatible allocation policy")
        if fund.allocation == "ai" and not (minds and model):
            raise ValueError("AI allocation requires an enabled model")
        policy.update(allocation=fund.allocation, macro_policy=allocation.paper_arm(fund))
    if desk and not live and desk["universe"]:
        policy["universe"] = compliance.digest(desk["universe"])
    if frozen and (live or not rolling) and frozen["body"].get("policy") != policy:
        raise JournalError("policy changed, start a separate book")
    if done := journal.find(date, "orders.frozen"):
        return done[-1]

    def say(who: str, kind: str, body: dict, inputs: list[dict]) -> dict:
        return journal.append(who=who, kind=kind, cycle=date, body=body, inputs=[e["id"] for e in inputs],
                              data_asof=date)

    if desk:
        previous_profile = journal.last("research.profile")
        if not previous_profile or previous_profile["body"]["digest"] != compliance.digest(desk):
            say("owner", "research.profile", dict(settings=desk, digest=compliance.digest(desk)), [])
    try:
        # Month ranks use only data from before the month. They must exist before charging fees.
        members = universe.ensure(fund, lake, date) if frozen else None
        value = settlement.post(fund, lake, journal, ledger, raw, date, data, frozen, live, say)
        if not frozen:
            members = universe.ensure(fund, lake, date)
        if members:
            say("steward", "universe.set", members, [data])
        if live:
            if lake.db.execute("SELECT max(date) FROM sessions").fetchone()[0] != date:
                raise Stop("compliance", "no later session in the store check failed")
            if not sessions.timely(fund.market.key, date, journal.clock()):
                raise Stop("compliance", "settled only, outside the live order window")
            if not journal.find(date, "data.reference"):
                if shared:
                    if shared["body"].get("normalized") != lake.reference_digest(date, fund.benchmark):
                        raise Stop("steward", "reference inputs differ from the primary book")
                    details = shared["body"]
                else:
                    counts = reference.nightly(fund, lake, raw, client, date)
                    details = {"counts": counts, "normalized": lake.reference_digest(date, fund.benchmark)}
                say("steward", "data.reference", details, [data])
        targets, inputs = {}, [value]
        if live:
            inputs.append(journal.find(date, "data.reference")[-1])
        allocated = bool(fund.allocation) or fund.experiment in allocation.CONTROL
        tonight = fund
        if allocated:
            if minds and not fund.allocation:
                raise ValueError("allocation replays use deterministic budgets")
            last_scale = journal.last("pod.scale")
            prior_plan = last_scale["body"]["detail"].get("allocation") if last_scale else None
            if fund.allocation:
                try:
                    plan = allocation.paper_plan(fund, date, prior_plan, journal)
                except ValueError as exc:
                    raise Stop("allocator", str(exc)) from exc
            else:
                plan = allocation.assess(fund.experiment, fund.market.key, date, fund.macro, prior_plan)
            changed = not prior_plan or prior_plan["regime"] != plan["regime"]
            # Fund-wide targets replace the legacy earnings allocation and ETF overlay.
            # No intraday fills are inferred from daily data.
            budgets = Section((("low_beta", plan["low_beta"]), ("momentum", plan["momentum"]),
                               ("earnings_drift", 0.)))
            limits = Section(tuple((k, (0. if changed else min(v, .001)) if k == "band" else v)
                                   for k, v in fund.limits.values))
            tonight = replace(fund, pods=budgets, limits=limits)
            overlay_body = {"scale": 1., "trend": None, "curve": None, "detail": {"allocation": plan}}
            before = journal.last("pod.targets", "pod.low_beta")
            body = momentum.targets(fund, lake, date, before["body"] if before else None, low_beta=True)
            targets["low_beta"] = body["targets"]
            if fund.allocation and not body["targets"]:
                raise Stop("allocator", "No eligible low-beta holdings")
            inputs.append(say("pod.low_beta", "pod.targets", body, [data]))
        else:
            overlay_body = overlay.scale(fund, lake, date) if fund.experiment else None
        warming = bool(overlay_body and overlay_body["detail"].get("warming"))
        for name, pod in PODS:
            if not warming and (getattr(tonight.pods, name) > 0 or (allocated and name == "momentum")):
                before = journal.last("pod.targets", f"pod.{name}")
                body = pod.targets(fund, lake, date, before["body"] if before else None)
                targets[name] = body["targets"]
                inputs.append(say(f"pod.{name}", "pod.targets", body, [data]))
        exposure = say("pod.overlay", "pod.scale", overlay_body or overlay.scale(fund, lake, date), [data])
        bars, positions, navs = market.day(lake, date), ledger.positions(), ledger.navs()
        if live and minds and model is not None and not journal.find(date, "analyst.note"):
            watched = (set().union(*targets.values()) | positions.keys()) - {fund.benchmark}
            try:
                for note in analyst.review(fund, lake, raw, client, model, date, watched):
                    say("analyst", "analyst.note", note, [data])
            except (ValueError, RuntimeError, OSError):
                pass  # a late or failing analyst is skipped: it never holds the cycle
        notes = [e for e in journal.entries() if e["kind"] == "analyst.note" and e["body"]["flag"] == "review"
                 and minds and e["cycle"] <= date <= e["body"]["expires"]]
        previous, since = _brake_memory(journal)
        scale, blocked = exposure["body"]["scale"], {n["body"]["symbol"] for n in notes}
        capital = plan if fund.allocation else None
        if minds:  # the thinking desks move the book only inside the room the committee's gate leaves them
            watched = (set().union(*targets.values()) | positions.keys()) - {fund.benchmark}
            stance = committee.meet(tonight, lake, journal, raw, client, model, date, targets, scale,
                                    watched, say, data, desk=desk, plan=capital, scale_entry=exposure)
            scale, tonight, blocked = stance.exposure, committee.adjust(tonight, stance.__dict__), blocked | stance.avoid
            inputs.append(stance.entries[-1])
        if capital:
            status = stance.entries[-1]["body"]["status"] if minds and fund.allocation == "ai" else "rules"
            share = stance.momentum_share if minds else None
            budget = allocation.applied(capital, tonight.limits.gross, share, status)
            tonight = replace(tonight, pods=Section((("low_beta", budget["low_beta"]),
                                                     ("momentum", budget["momentum"]), ("earnings_drift", 0.))))
            inputs.append(say("allocator", "allocation.applied", budget, [exposure, *inputs]))
        mix = None
        if fund.primary_mandates:
            from .desk import primary
            try:
                capacity = tonight.pods.momentum * tonight.limits.gross
                brake = risk.brake(tonight, navs, previous, since)[0]
                mix = primary.plan(fund, lake, journal, date, capacity, brake)
            except primary.ERRORS as exc:
                raise Stop("allocator", f"Cannot verify primary mandates: {exc}") from exc
            prior = next((e for e in reversed(journal.entries()) if e["kind"] == "mandates.applied"
                          and e["cycle"] < date), None)
            names = primary.focus(mix) | primary.focus(prior["body"] if prior else {})
            tonight = replace(tonight, mandate_names=frozenset(names))
            inputs.append(say("allocator", "mandates.applied", mix, [*inputs, exposure]))
        book = say("pm", "pm.book", pm.propose(tonight, targets, scale, positions, bars, navs[-1][1], blocked, mix),
                   [*inputs, exposure, *notes])
        decision = say("risk", "risk.decision",
                       risk.review(tonight, lake, date, book["body"], positions, bars, navs, previous, since), [book, value])
        if decision["body"]["verdict"] == "refuse":
            raise Stop("risk", decision["body"]["limits"][0]["action"])
        proof = say("compliance", "compliance.proof",
                    compliance.prove(fund, lake, journal, raw, date, decision, live), [decision])
        if proof["body"]["result"] != "pass":
            raise Stop("compliance", "; ".join(k for k, ok in proof["body"]["checks"].items() if not ok))
        orders = decision["body"]["orders"]
        body = {"orders": orders, "sha256": compliance.digest(orders), "count": len(orders),
                "mode": "live" if live else "simulated", "policy": policy}
        try:
            sealed = journal.append(who="cycle", kind="orders.frozen", cycle=date, body=body, data_asof=date,
                                    inputs=[decision["id"], proof["id"]],
                                    time_window=sessions.window(fund.market.key, date) if live else None)
        except JournalError as exc:
            if str(exc) != "outside the live order window":
                raise
            raise Stop("compliance", str(exc)) from exc
        ledger.seal(date, sealed["hash"])
        return sealed
    except Stop as stop:
        return say("cycle", "cycle.stopped", {"desk": stop.desk, "reason": str(stop)}, [])
    except STOPS as stop:
        return say("cycle", "cycle.stopped", {"desk": type(stop).__name__, "reason": str(stop)}, [])


def run(fund: Fund, state: Path, client: Client | None, date: str, *, journal: Journal | None = None,
        model: Model | None = None, book: str = "", minds: bool = False, desk=None) -> dict:
    """One live night: the data, then the decision. `book` names a second live book on the same data."""
    if book and fund.primary_mandates:
        raise ValueError("Secondary books cannot fund owner mandates")
    journal = journal or Journal(state / "journal.jsonl")
    if fund.experiment:
        raise ValueError("experimental policies are offline only")
    with writer(state):
        journal.verify()
        prior = journal.last("orders.frozen")
        if not book and prior and bool(prior["body"]["policy"].get("primary_mandates")) != fund.primary_mandates:
            raise JournalError("Primary mandate policy changed, start a separate book")
        result = _run(fund, state, client, date, journal, model, book, minds, desk)
        if not book and result["kind"] == "orders.frozen" and (state / "incubation.sqlite").is_file():
            from .incubation import after_close
            after_close(fund, state, journal, result)
        return result


def _run(fund, state, client, date, journal, model, book, minds, desk):
    if book and ((state / book).is_symlink() or Path(book).name != book or book == ".."):
        raise ValueError("invalid live book")
    if book:
        secondary = Journal(state / book / "journal.jsonl", journal.clock)
        secondary.verify()
        if secondary.last("data.replayed"):
            raise JournalError("cannot mix live and simulated books")
    data = intake(fund, state, client, date, journal=journal)
    if data["kind"] != "data.event":
        return data
    folder = state / book if book else state
    shared = (journal.find(date, "data.reference") or [None])[-1] if book else None
    if book and data["body"].get("backfill"):
        raise ValueError("secondary book requires live inputs")
    if book:  # the second book keeps its own journal and ledger; it starts from the same data message
        journal = secondary
        data = (journal.find(date, "data.event") or [None])[-1] or journal.append(
            who="steward", kind="data.event", cycle=date, body=data["body"], data_asof=date)
    lake, ledger = Lake(state / "lake.sqlite"), Ledger(folder / "ledger.sqlite")
    try:
        sealed = decide(fund, lake, journal, ledger, state / "raw", date, data, live=True, client=client, model=model,
                        minds=minds, shared=shared, desk=desk)
        feedback.after_close(fund, state / "lake.sqlite", journal, sealed, desk)
        return sealed
    finally:
        lake.close()
        ledger.close()


def simulate(fund: Fund, state: Path, start: str, end: str, name: str, *, journal: Journal | None = None,
             client: Client | None = None, model: Model | None = None, minds: bool = False, rolling: bool = False, desk=None) -> list[dict]:
    """Run the desks over stored sessions into a separate book. Marked simulated: nothing was pre-committed."""
    book = state / name
    journal = journal or Journal(book / "journal.jsonl")
    if not name or Path(name).name != name or book.is_symlink() or book.resolve().parent != state.resolve():
        raise ValueError("invalid simulated book")
    with writer(state):
        journal.verify(incremental=True)
        if journal.last("data.event"):
            raise JournalError("cannot mix live and simulated books")
        source = state / "lake.sqlite"
        if desk and desk["universe"]:
            from tempfile import TemporaryDirectory
            with TemporaryDirectory() as temp:
                local = Path(temp) / "lake.sqlite"
                feedback.snapshot(source, local, fund, desk["universe"], start, end)
                return _simulate(fund, state, start, end, book, journal, client, model, minds, rolling, desk, local)
        return _simulate(fund, state, start, end, book, journal, client, model, minds, rolling, desk, source)


def _simulate(fund, state, start, end, book, journal, client, model, minds, rolling, desk, source):
    lake, ledger = Lake(source), Ledger(book / "ledger.sqlite")
    try:
        out = []
        for date, in lake.db.execute("SELECT date FROM sessions WHERE date BETWEEN ? AND ? ORDER BY date",
                                     (start, end)).fetchall():
            data = (journal.find(date, "data.replayed") or [None])[-1] or journal.append(
                who="steward", kind="data.replayed", cycle=date, data_asof=date,
                body={"date": date, "bars": lake.db.execute("SELECT count(*) FROM bars WHERE date = ?", (date,)).fetchone()[0]})
            out.append(decide(fund, lake, journal, ledger, state / "raw", date, data, live=False, client=client,
                              model=model, minds=minds, rolling=rolling, desk=desk))
            feedback.after_close(fund, source, journal, out[-1], desk)
            if out[-1]["kind"] == "cycle.stopped":
                break
        return out
    finally:
        lake.close()
        ledger.close()


def prepare(fund: Fund, state: Path, client: Client | None, start: str, end: str) -> dict:
    """Reference data a simulation needs over a past span: index fund, yields, earnings, universes, sectors."""
    lake, raw = Lake(state / "lake.sqlite"), state / "raw"
    try:
        counts = {"benchmark": reference.benchmark(fund, lake, raw, client, end),
                  "yields": reference.yields(fund, lake, raw, client, end), "earnings": 0, "universes": 0}
        if fund.pods.earnings_drift > 0:
            for first, last in reference.spans(start, reference.shift(end, 7), 30):
                counts["earnings"] += reference.earnings(fund, lake, raw, client, first, last, f"earnings-{first}")
        months = sorted({d[:7] for d, in lake.db.execute("SELECT date FROM sessions WHERE date BETWEEN ? AND ?", (start, end))})
        codes: set[str] = set()
        for month in months:
            counts["universes"] += universe.ensure(fund, lake, f"{month}-01") is not None
            codes |= lake.universe(month).keys()
        counts["sectors"] = reference.sectors(fund, lake, raw, client, end, sorted(codes))
        return counts
    finally:
        lake.close()


def letter(fund: Fund, state: Path, book: Path, date: str, model: Model | None, *,
           journal: Journal | None = None) -> dict | None:
    """Draft the weekly letter of a book (the live one or a simulated one) and record it."""
    journal = journal or Journal(book / "journal.jsonl")
    lake, ledger = Lake(state / "lake.sqlite"), Ledger(book / "ledger.sqlite")
    try:
        body = reporter.draft(fund, lake, ledger, journal, book / "letters", date, model)
    finally:
        lake.close()
        ledger.close()
    return journal.append(who="reporter", kind="report.draft", cycle=body["week"], body=body) if body else None


def write_page(fund: Fund, state: Path, book: Path, *, demo_committee: bool = False) -> Path:
    """Write the status page of a book and its floor next to its journal."""
    entries = Journal(book / "journal.jsonl").entries()
    sealed = next((e["body"]["mode"] for e in reversed(entries) if e["kind"] == "orders.frozen"), "simulated")
    mode = "demo" if fund.name == "demo" else "live" if book == state or sealed == "live" else "simulated"
    lake, ledger = Lake(state / "lake.sqlite"), Ledger(book / "ledger.sqlite")
    try:
        packet = None
        if demo_committee:
            from .committee import snapshot
            packet = snapshot(fund, lake, entries, synthetic=True)
        html = status.render(fund, lake, ledger, Journal(book / "journal.jsonl"), mode)
        index = market.proxy_curve(lake, fund.benchmark, [d for d, _ in ledger.navs()])
    finally:
        lake.close()
        ledger.close()
    if any(e["kind"] == "orders.frozen" and e["body"]["policy"].get("primary_mandates") for e in entries):
        from .desk import attribution
        attribution.write(fund, book)
    (book / "page.html").write_text(html)
    (book / "floor.html").write_text(floor.render(fund, entries, mode, index, committee=packet))
    return book / "page.html"


def owner(state: Path, decision: str, note: str, date: str, *, journal: Journal | None = None) -> dict:
    """Record a decision only the owner can take."""
    if decision not in OWNER_DECISIONS or len(note) > 500:
        raise ValueError(f"owner decisions: {', '.join(sorted(OWNER_DECISIONS))}; note of at most 500 characters")
    with writer(state):
        journal = journal or Journal(state / "journal.jsonl")
        journal.verify()
        last = journal.last("risk.decision")
        if not (state / "ledger.sqlite").exists() or not last or _brake_memory(journal)[0] != "flat":
            raise ValueError("no active flat brake to release")
        ledger = Ledger(state / "ledger.sqlite")
        try:
            navs = ledger.navs()
            if not navs or last["cycle"] != navs[-1][0] or date < last["cycle"]:
                raise ValueError("release needs the latest completed risk decision")
            if ledger.positions() or ledger.replay()[0]:
                raise ValueError("cannot release while positions remain")
        finally:
            ledger.close()
        return journal.append(who="owner", kind="owner.decision", cycle=last["cycle"],
                              body={"decision": decision, "note": note})


def seed(fund: Fund, state: Path, client: Client | None, source: Path, start: str, end: str, today: str, *,
         journal: Journal | None = None) -> dict:
    """Fill an empty lake from a raw cache; later sessions then come from the nightly files."""
    journal = journal or Journal(state / "journal.jsonl")
    lake = Lake(state / "lake.sqlite")
    try:
        if lake.has_bars():
            raise seeding.SeedError("seed only an empty lake")
        steward.refresh_listing(fund, lake, state / "raw", client, today)
        body = seeding.seed(fund, lake, source, start, end)
    finally:
        lake.close()
    return journal.append(who="steward", kind="data.seeded", cycle=end, body=body, data_asof=end)
