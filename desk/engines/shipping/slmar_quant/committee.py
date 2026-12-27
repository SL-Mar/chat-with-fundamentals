"""Separate committee experiment on sealed SLMar Quant snapshots."""

import hashlib, json, os, gzip
from pathlib import Path
from datetime import datetime, timedelta
from .analyst import worker, MODEL
from .committee_audit import audit, check, line, direction_flags
from .feeds import stamp, utc

BASE = Path(__file__).resolve().parent
LIMITS = (
    "All tanker classes combined. No vessel direction, MR fixtures, cargo destinations, "
    "charters or verified cargo attribution. Headlines are leads only. Compare dates before drawing links."
)
FORM = (
    " Use plain English. Write no numbers, dates, magnitudes or quantities in any field. "
    "Use qualitative conditional reasoning. Never assert a confirmed MR demand movement."
)
SIGNAL = (
    " For Signal copy a single lowercase evidence key exactly. For Trend copy its observed trend "
    "exactly (rising, falling or flat), regardless of your stance. Do not restate observed values in prose."
)
ROLES = ["bull", "bear", "auditor", "devil", "chair", "reviewer"]
PROTOCOL = [
    "Use exactly the frozen evidence and matched previous question from each baseline brief. No new retrieval. Keep the original result hidden from all model calls.",
    "Independent bull and bear contexts, deterministic audit, causal challenge, committee chief and a fresh reviewer context on the same local Qwen3 14B.",
    "Recompute published levels, units, periods and changes from stored observations. Require checked references. Screen qualitative output for unsupported quantities and direction conflicts.",
    "Allow one correction of a failed role and one chair revision on reviewer request. Retain all attempts. No acceptance on an audit failure or unresolved revision.",
    "Grade the usefulness of both reports separately. Only paired owner assessments from prospective briefs count. Existing briefs are retrospective and excluded.",
    "Deduplicate forecast targets in the baseline only. This experiment evaluates reasoning. It does not create separate traffic forecasts or validate MR freight rates.",
]


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write(p, x):
    data = json.dumps(x, ensure_ascii=False, allow_nan=False).encode()
    if p.suffix == ".gz":
        data = gzip.compress(data, mtime=0)
    tmp = p.with_suffix(".partial")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def read(p):
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix == ".gz" else data)


def path(root, n):
    return root / "committee" / f"case-{n:02}.gz"


def case(root, n):
    p = path(root, n)
    brief = root / f"brief-{n:02}.gz"
    if not p.exists() or not brief.exists():
        return None
    obj = read(p)
    if obj["input"] != digest(brief) or obj["slot"] != n:
        raise ValueError("Committee input changed")
    return obj


def deliberate(b, ask, report, notify=lambda k: None, deadline=None):
    events = report["events"]

    def event(role, say, parents, details=None, output=None, issues=None, inputs=None):
        events.append(
            dict(
                role=role,
                at=stamp(),
                say=say,
                parents=parents,
                details=details or [],
                output=output or {},
                issues=issues or [],
                inputs=inputs or [],
            )
        )

    notify("auditor")
    facts = audit(b)
    report["facts"] = facts
    report["baselineFlags"] = direction_flags(
        b["notes"].get("Chief analyst", {}).get("Hypothesis", ""), facts
    )
    evidence = {k: line(f) for k, f in facts.items()}
    packet = dict(
        market_proxies=b.get("marketNotes", []),
        as_of=b["sealed"],
        facts=evidence,
        limitations=LIMITS,
        headlines=[x["title"] for x in b["headlines"]],
        previous_question=b.get("prior", ""),
        updates=b.get("updates", []),
    )
    event(
        "auditor",
        f"{len(facts)} indicators reconciled with source observations.",
        ["feeds", "checks"],
        inputs=list(evidence.values()),
    )
    if not facts:
        report.update(
            status="insufficient evidence", reason="No current quantitative series."
        )
        return

    def call(role, task, fields, context, parents, allowed=None):
        issue = []
        for attempt in range(2):
            if deadline and utc() >= deadline:
                raise TimeoutError("Time limit")
            notify(role)
            out = ask(
                task + FORM + (SIGNAL if "Signal" in fields else ""),
                dict(packet, **context, correction=issue),
                fields,
            )
            issue = check(out, facts)
            if set(out) != set(fields):
                issue.append("Missing or unexpected output field")
            if allowed and out.get(fields[0], "").strip().lower() not in allowed:
                issue.append("Use one of " + ", ".join(allowed))
            key = out.get("Signal", "").strip().lower()
            details = [
                f"{k} · {out[k]}"
                for k in fields[1:]
                if k not in ("Signal", "Trend") and k in out
            ]
            if key in facts:
                details.insert(0, evidence[key])
            event(
                role,
                out.get(fields[0], "No response"),
                parents,
                details,
                out,
                issue,
                [*evidence.values(), LIMITS, *packet["headlines"]],
            )
            if not issue:
                return out
            event(
                "auditor",
                "Statement withheld. " + " ".join(issue),
                [role],
                issues=issue,
            )
        return None

    sides = {}
    for role, stance in [("bull", "stronger"), ("bear", "weaker")]:
        sides[role] = call(
            role,
            "Build the strongest case anchored in the ACTUAL observed trend for "
            + stance
            + " Atlantic MR demand using a relevant signal. Explain why its observed direction might cause this. In Falsifier give an observable contrary result. Do not assume a reversal to make your case.",
            ["Case", "Falsifier", "Signal", "Trend"],
            {},
            ["auditor", "headlines"],
        )
    if not all(sides.values()):
        report.update(
            status="reject", reason="An advocacy desk failed the evidence check twice."
        )
        return
    event(
        "auditor",
        "Both arguments cite verified observation directions.",
        ["bull", "bear"],
        [evidence[x["Signal"].lower().strip()] for x in sides.values()],
    )
    devil = call(
        "devil",
        "Challenge both causal chains. Name an alternative mechanism and the missing evidence that could distinguish it.",
        ["Challenge", "Alternative", "Missing"],
        sides,
        ["bull", "bear", "auditor"],
    )
    if not devil:
        report.update(status="reject", reason="Causal challenge failed audit.")
        return
    revision = {}
    for ix in range(2):
        chief = call(
            "chair",
            "Weigh both cases and the causal objection. Write a testable conditional hypothesis. For Conclusion choose exactly insufficient evidence, stronger or weaker. Use insufficient evidence when aggregate proxies cannot establish MR demand. The code tests whether your selected signal continues in its observed direction on the next release. Explain the limitation of that check in Caveat.",
            ["Conclusion", "Hypothesis", "Caveat", "Signal", "Trend"],
            dict(sides, devil=devil, **revision),
            ["bull", "bear", "auditor", "devil"] + (["reviewer"] if ix else []),
            ["insufficient evidence", "stronger", "weaker"],
        )
        if not chief:
            report.update(status="reject", reason="Chair failed evidence checks.")
            return
        key = chief["Signal"].strip().lower()
        reference = facts[key]
        verb = {"rising": "above", "falling": "below", "flat": "equal to"}[
            reference["trend"]
        ]
        chief = dict(
            chief,
            Next=f"Is the next newly observed {reference['label']} reading {verb} {reference['level']:g} {reference['unit']}? This tests persistence only.",
        )
        report["proposal"] = chief
        report["events"][-1]["details"].append(chief["Next"])
        event(
            "auditor",
            "Chair’s selected direction reconciled. No unapproved numeric expression detected.",
            ["chair"],
            [evidence[chief["Signal"].strip().lower()]],
        )
        review = call(
            "reviewer",
            "Independently scrutinize the written conclusion against the supplied facts, both sides and objections. For Decision use exactly accept, reject or revise. Accept a justified abstention. Reject unsupported causation. Require a testable next check. Give the concrete reason.",
            ["Decision", "Reason"],
            dict(sides, devil=devil, proposal=chief),
            ["chair", "auditor", "devil", "bull", "bear"],
            ["accept", "reject", "revise"],
        )
        if not review:
            report.update(status="reject", reason="Reviewer failed evidence checks.")
            return
        decision = review["Decision"].strip().lower()
        report.update(reason=review["Reason"], decision=decision)
        if decision == "revise" and ix == 0:
            revision = dict(previous_draft=chief, requested_revision=review["Reason"])
            continue
        if decision != "accept":
            report["status"] = "reject" if decision == "reject" else "revision required"
        elif chief["Conclusion"].strip().lower() == "insufficient evidence":
            report["status"] = "insufficient evidence"
        elif not any(
            k in chief["Hypothesis"].lower().split()
            for k in ("if", "could", "may", "might", "would")
        ):
            report.update(
                status="withheld",
                reason="Aggregate data cannot confirm MR-specific direction. Directional finding withheld.",
            )
            event(
                "auditor",
                report["reason"],
                ["reviewer", "chair"],
                issues=[report["reason"]],
            )
        else:
            report["status"] = "accepted conditional hypothesis"
        return


def run_one(root, n, kind, deadline, notify=lambda k: None):
    src = root / f"brief-{n:02}.gz"
    b = read(src)
    report = dict(
        slot=n,
        sealed=b["sealed"],
        input=digest(src),
        model=MODEL,
        kind=kind,
        started=stamp(),
        status="incomplete",
        reason="",
        events=[],
        facts={},
        baselineFlags=[],
    )
    try:
        with worker(None) as ask:
            deliberate(b, ask, report, notify, deadline)
    except Exception as e:
        report.update(
            status="incomplete", reason="No committee endorsement. " + type(e).__name__
        )
    report["finished"] = stamp()
    return report


def register(root):
    folder = root / "committee"
    folder.mkdir(exist_ok=True, mode=0o700)
    file = folder / "protocol.json"
    if file.exists():
        return read(file)
    b = read(root / "protocol.json")
    protocol = dict(
        start=stamp(),
        end=b["end"],
        model=MODEL,
        rules=PROTOCOL,
        retrospective=[
            int(p.stem.split("-")[1]) for p in sorted(root.glob("brief-*.gz"))
        ],
        build={
            k: digest(BASE / k)
            for k in ("committee.py", "committee_audit.py", "analyst.py")
        },
    )
    write(file, protocol)
    return protocol


def comparison(root):
    folder = root / "committee"
    if not (folder / "protocol.json").exists():
        return None
    protocol = read(folder / "protocol.json")
    rows = [
        case(root, int(p.stem.split("-")[1])) for p in sorted(folder.glob("case-*.gz"))
    ]
    baseline = {x["slot"]: x for x in map(read, sorted(root.glob("review-*.json")))}
    reviews = list(map(read, sorted(folder.glob("review-*.json"))))
    shadow = {x["slot"]: x for x in reviews}
    prospective = [r for r in rows if r["kind"] == "prospective"]
    pairs = [
        dict(
            slot=r["slot"],
            baseline=baseline[r["slot"]]["rating"],
            committee=shadow[r["slot"]]["rating"],
        )
        for r in prospective
        if r["slot"] in baseline and r["slot"] in shadow and r["status"] != "incomplete"
    ]
    followups = []
    for i, r in enumerate(rows):
        if not r.get("proposal") or r["status"] == "incomplete":
            continue
        key = r["proposal"]["Signal"].strip().lower()
        f = r["facts"][key]
        for later in rows[i + 1 :]:
            next_obs = later["facts"].get(key)
            if next_obs and next_obs["end"] > f["end"]:
                a, z = f["level"], next_obs["level"]
                observed = "rising" if z > a else "falling" if z < a else "flat"
                followups.append(
                    dict(
                        slot=r["slot"],
                        seen=later["slot"],
                        end=next_obs["end"],
                        level=z,
                        unit=f["unit"],
                        persisted=observed == f["trend"],
                    )
                )
                break
    return dict(
        protocol=protocol,
        followups=followups,
        slots=[r["slot"] for r in rows],
        reviews=reviews,
        prospective=len(prospective),
        incomplete=sum(r["status"] == "incomplete" for r in prospective),
        conflicts=sum(bool(r["baselineFlags"]) for r in prospective),
        withheld=sum(
            r["status"] in ("reject", "withheld", "revision required")
            for r in prospective
        ),
        corrections=sum(any(e["issues"] for e in r["events"]) for r in prospective),
        pairs=pairs,
    )


def tick(root, notify=lambda k: None):
    folder = root / "committee"
    if not (folder / "protocol.json").exists():
        return
    protocol = read(folder / "protocol.json")
    deadline = datetime.fromisoformat(protocol["end"])
    if utc() >= deadline:
        if not (folder / "assessment.json").exists():
            summary = comparison(root)
            summary.update(
                closed=stamp(),
                evidence={p.name: digest(p) for p in folder.glob("case-*.gz")},
            )
            write(folder / "assessment.json", summary)
        return
    pending = [
        int(p.stem.split("-")[1])
        for p in sorted(root.glob("brief-*.gz"))
        if not (folder / p.name.replace("brief", "case")).exists()
    ]
    if not pending or utc() + timedelta(minutes=10) >= deadline:
        return
    if not all(digest(BASE / k) == v for k, v in protocol["build"].items()):
        raise RuntimeError("Committee implementation changed during trial")
    n = pending[0]
    kind = "retrospective" if n in protocol["retrospective"] else "prospective"
    result = run_one(root, n, kind, min(deadline, utc() + timedelta(minutes=8)), notify)
    if utc() < deadline and not path(root, n).exists():
        write(path(root, n), result)
