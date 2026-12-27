"""Reproducible fictional scenario. This build script never opens a local study."""

from datetime import datetime, timezone, timedelta
from math import sin, exp
from random import Random
from unittest.mock import patch
from slmar_quant import feeds, desks, committee, physical, markets, pilot

FIRST = datetime(2025, 3, 7, 9, tzinfo=timezone.utc)
DAY = timedelta(days=1)


def scenario(i, previous):
    now = FIRST + 7 * i * DAY
    day = now.date()
    obs = {}

    def add(source, data):
        obs[source] = dict(
            status="current", at=now.isoformat(), last=str(day), data=data
        )

    weekly = [1280, 1325, 1275, 1350, 1410, 1500, 1460, 1420]
    add(
        "Exports",
        {
            "Exports": {
                str(day - 7 * k * DAY): weekly[4 + i - k]
                if k <= 4 + i
                else 1200 + 17 * (k % 5)
                for k in range(12)
            }
        },
    )
    for k in ["Brent", "WTI", "Diesel"]:
        series = {}
        for j in range(90):
            t = 7 * i - j
            price = 78 - 0.13 * t + 1.6 * sin(0.27 * t)
            spread = 21 + 3.1 * sin(0.26 * t) + 0.06 * t
            series[str(day - j * DAY)] = round(
                {
                    "Brent": price,
                    "Diesel": (price + spread) / 42,
                    "WTI": price - 4 + sin(0.45 * t),
                }[k],
                3,
            )
        add(k, dict([(k, series)]))
    ports = {}
    for ix, k in enumerate(feeds.LANES):
        series = {}
        for j in range(85):
            t = 7 * i - j
            pulse = (
                ([0, 5, -2, 4] if ix == 0 else [2, -4, -1, 3])[max(0, (t + 6) // 7)]
                if ix < 2
                else 0
            )
            series[str(day - j * DAY)] = round(
                [36, 49, 12, 10, 14, 24][ix] + 3 * sin(0.46 * t + ix) + pulse
            )
        ports[k] = series
    add("PortWatch", ports)
    title = [
        "A pilot terminal reopens after maintenance",
        "A fictional terminal reports a loading queue",
        "Local storage buffers absorb surplus supply",
        "A second terminal resumes loading",
    ][i]
    for k in feeds.NEWS:
        add(
            k,
            [dict(date=now.isoformat(), title=title, url="", publisher="Scenario desk")]
            if k == "Shipping"
            else [],
        )
    metrics = desks.metrics(desks.current(obs))
    readings = physical.investigate(metrics, previous)
    items = [x["facts"] for x in readings]
    cfg = markets.plan("research", None, 5, 30)
    series = {}
    for ix, k in enumerate(cfg["symbols"]):
        rnd = Random(987 + ix)
        series[k] = {}
        price = 38 + ix
        for t in range(-1825, 7 * i):
            d = FIRST.date() + t * DAY
            if d.weekday() < 5:
                price *= exp(rnd.gauss(0.0001, 0.009 if ix == 0 else 0.021))
                series[k][str(d)] = round(price, 3)
    market = markets.compare(cfg, series, day)
    context = markets.readout(market)
    thesis = [
        "Reopening could clear delayed departures. Wait for a second export observation.",
        "More US exports and heavier Gibraltar traffic could point to a Mediterranean pull.",
        "Exports eased after the queue report. The temporary catch-up explanation deserves another look.",
        "The passages moved together. That complicates a simple export-led explanation.",
    ][i]
    notes = {
        "Energy": {"Reading": items[1], "Caveat": items[2]},
        "Maritime traffic": {"Reading": items[0], "Caveat": readings[0]["limit"]},
        "Geopolitics": {"Reading": title, "Caveat": "This is a fictional event."},
        "Research": {
            "Alternative": "A temporary loading backlog could move departures between weeks.",
            "Test": "Compare the export change with the next non-overlapping transit week.",
        },
        "Chief analyst": {
            "Hypothesis": thesis,
            "Challenge": "Traffic mixes ship sizes, ballast passages and loaded voyages.",
            "Check next": readings[0]["question"],
        },
    }
    b = dict(
        slot=i,
        sealed=now.isoformat(),
        observations=obs,
        headlines=desks.clips(obs),
        metrics=metrics,
        forecasts=desks.predict(desks.current(obs), now),
        notes=notes,
        physical=readings,
        prior=readings[0]["question"] if i else "",
        errors=[],
        updates=[m["label"] for m in metrics],
        market=market,
        marketNotes=context,
    )
    queue = [
        {
            "Case": "An increase in distillate exports could support more Atlantic liftings if Europe is the buyer.",
            "Falsifier": "Check whether US export growth persists.",
            "Signal": "exports",
        },
        {
            "Case": "Local storage releases may temporarily displace seaborne cargoes.",
            "Falsifier": "Persistent traffic growth would weaken that explanation.",
            "Signal": "dover",
        },
        {
            "Challenge": "Neither side knows the destination of cargoes.",
            "Alternative": "Departures delayed by maintenance could briefly inflate traffic.",
            "Missing": "Loaded voyages by destination and vessel class.",
        },
        {
            "Conclusion": "insufficient evidence",
            "Hypothesis": thesis,
            "Caveat": "Matched cargo records would distinguish exports from unrelated sailings.",
            "Signal": "exports",
        },
        {
            "Decision": "accept",
            "Reason": "The proposed explanation remains conditional. The observed traffic cannot determine a destination.",
        },
    ]

    def scripted(task, facts, fields):
        row = queue.pop(0)
        if "Signal" in row:
            row["Trend"] = record["facts"][row["Signal"]]["trend"]
        return row

    record = dict(
        events=[],
        kind="synthetic",
        sealed=b["sealed"],
        finished=b["sealed"],
        input="fictional",
    )
    with patch.object(committee, "stamp", return_value=b["sealed"]):
        committee.deliberate(b, scripted, record)
    return dict(brief=b, committee=record, trace={})


def demo():
    sessions = []
    for i in range(4):
        sessions.append(
            scenario(i, sessions[-1]["brief"]["physical"] if sessions else [])
        )
    reports = [x["brief"] for x in sessions]
    protocol = dict(
        start=reports[0]["sealed"],
        end=reports[-1]["sealed"],
        rules=[
            "All observations, prices, desk responses and outcomes are synthetic.",
            "Forecasts and spreads are calculated from the fictional data. No live performance claim.",
        ],
        sources={},
    )
    state = dict(
        demo=True,
        status="Synthetic replay",
        closed=False,
        protocol=protocol,
        now=reports[-1]["sealed"],
        hour=0,
        score=pilot.summary(reports),
        watch=[],
        checked={},
        reviews=[],
        archive=[dict(slot=b["slot"], sealed=b["sealed"]) for b in reports],
        committee=dict(
            slots=list(range(4)),
            prospective=0,
            incomplete=0,
            corrections=0,
            withheld=0,
            conflicts=0,
            pairs=[],
            reviews=[],
            followups=[],
            protocol=protocol,
        ),
    )
    return dict(state=state, sessions=sessions)
