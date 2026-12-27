from .feeds import DAY, LANES, NEWS, date, utc
from statistics import mean
from .analyst import worker, MODEL
from .board_events import event


def current(obs):
    return {
        k: v
        for src, row in obs.items()
        if src not in NEWS and row["status"] == "current"
        for k, v in row["data"].items()
    }


def clips(obs):
    pool = {}
    for source in NEWS:
        for i in obs.get(source, {}).get("data", []):
            pool.setdefault(i["title"].lower().split(" - ")[0][:65], i)
    return sorted(pool.values(), key=lambda i: i["date"], reverse=True)[:8]


def metrics(data):
    measures = []

    def record(label, series, n, unit, period, src):
        days = sorted(series)
        if len(days) < n + 1:
            return
        x, y = days[-1], days[-1 - n]
        measures.append(
            dict(
                label=label,
                value=round(series[x], 3),
                change=round(series[x] - series[y], 3),
                unit=unit,
                end=x,
                base=y,
                period=period,
                source=src,
                trace=[round(series[d], 3) for d in days[-35:]],
            )
        )

    for k, label, unit in [
        ("Diesel", "US Gulf diesel", "$/gal"),
        ("Brent", "Brent", "$/bbl"),
        ("WTI", "WTI", "$/bbl"),
        ("Exports", "US distillate exports", "kb/d"),
    ]:
        record(
            label,
            data.get(k, {}),
            1 if k == "Exports" else 5,
            unit,
            "prior release" if k == "Exports" else "5 observations",
            k,
        )
    for k, multiplier, name in [
        ("Diesel", 42, "US Gulf diesel less Brent"),
        ("WTI", 1, "Brent less WTI"),
    ]:
        s = {
            d: (data[k][d] * multiplier - data["Brent"][d])
            * (1 if k == "Diesel" else -1)
            for d in data.get(k, {}).keys() & data.get("Brent", {}).keys()
        }
        record(name, s, 5, "$/bbl", "5 observations", k + " + Brent")
    for lane in LANES:
        s = data.get(lane, {})
        weekly = {}
        for d in sorted(s):
            week = [(date.fromisoformat(d) - i * DAY).isoformat() for i in range(7)]
            if all(x in s for x in week):
                weekly[d] = sum(s[x] for x in week)
        if (
            len(weekly) >= 8
            and (date.fromisoformat(max(weekly)) - 7 * DAY).isoformat()
            == sorted(weekly)[-8]
            and max(weekly) == max(s)
        ):
            record(lane, weekly, 7, "tankers / 7d", "previous week", "PortWatch")
    return measures


def predict(data, now):
    tomorrow = now.date() + DAY
    out = []
    for lane in LANES[:2]:
        s = data.get(lane, {})
        days = sorted(d for d in s if d < now.date().isoformat())
        matched = [
            d for d in days if date.fromisoformat(d).weekday() == tomorrow.weekday()
        ][-6:]
        if len(days) < 42 or len(matched) != 6:
            continue
        out.append(
            dict(
                lane=lane,
                target=tomorrow.isoformat(),
                asof=days[-1],
                estimate=round(mean(s[d] for d in matched), 2),
                baseline=round(mean(s[d] for d in days[-28:]), 2),
            )
        )
    return out


def scores(reports):
    ledger = {}
    for r in reports:
        if "sealed" not in r:
            continue
        for (_, lane), f in ledger.items():
            actual = (
                r.get("observations", {})
                .get("PortWatch", {})
                .get("data", {})
                .get(lane, {})
                .get(f["target"])
            )
            if (
                actual is not None
                and r["sealed"][:10] > f["target"]
                and "actual" not in f
            ):
                f.update(actual=actual, seen=r["sealed"])
        for f in r["forecasts"]:
            if f["target"] > r["sealed"][:10]:
                ledger.setdefault((f["target"], f["lane"]), dict(f, issued=r["sealed"]))
    return list(ledger.values())


def changed(points, previous):
    old = {x["label"]: x for x in previous.get("metrics", [])}
    return [
        m["label"]
        for m in points
        if m["label"] not in old
        or (old[m["label"]]["value"], old[m["label"]]["end"]) != (m["value"], m["end"])
    ]


def analyse(obs, home, previous, context=None):
    data = current(obs)
    points = metrics(data)
    news = clips(obs)
    facts = [
        {k: v for k, v in m.items() if k not in ("trace", "period")} for m in points
    ]
    prior = previous.get("notes", {}).get("Chief analyst", {}).get("Check next", "")
    updates = changed(points, previous)
    notes = {}
    work = [
        (
            "Energy",
            "Interpret products, crude and exports. Identify the commercial limitation of these mixed-location spreads.",
            [m for m in facts if m["source"] != "PortWatch"],
        ),
        (
            "Maritime traffic",
            "Compare seven-day transit counts across corridors. Avoid inferring direction or cargo.",
            [m for m in facts if m["source"] == "PortWatch"],
        ),
        (
            "Geopolitics",
            "Select the most relevant reported lead for Atlantic product tankers. Attribute it. In Caveat explain what needs corroboration in a full sentence.",
            [i["title"] for i in news],
        ),
    ]
    errors = []
    try:
        with worker(home) as ask:

            def run(d, task, evidence, keys):
                event(d, "reading")
                try:
                    notes[d] = ask(task, evidence, keys)
                except Exception as e:
                    errors.append(d + " " + type(e).__name__)
                event(d, "written" if d in notes else "failed")

            for d, task, e in work:
                if e:
                    run(d, task, e, ["Reading", "Caveat"])
            if facts:
                run(
                    "Research",
                    "Challenge a proposed link between tanker demand and these observations. Propose a falsifiable alternative and one observable test. The weekday model is scored separately.",
                    dict(metrics=facts, desks=notes, market_proxies=context),
                    ["Alternative", "Test"],
                )
                run(
                    "Chief analyst",
                    "Write a short internal brief. Identify one hypothesis for Atlantic medium range product tankers and the strongest objection. Set one specific next check using ONLY these series in their next release. No deadlines, fixtures or external inputs. If no series have updated explicitly say so. Cite EIA for diesel, exports and Brent, PortWatch for traffic. No claims of actual MR rates or fixtures. Revisit the prior check only if new evidence warrants it.",
                    dict(
                        today=utc().date().isoformat(),
                        updated_series=updates,
                        observations=facts,
                        desks=notes,
                        prior_question=prior,
                        market_proxies=context,
                    ),
                    ["Hypothesis", "Challenge", "Check next"],
                )
    except Exception as e:
        errors.append("Worker " + type(e).__name__)
    event("forecast", "calculating")
    now = utc()
    return dict(
        observations=obs,
        metrics=points,
        headlines=news,
        forecasts=predict(data, now),
        notes=notes,
        errors=errors,
        model=MODEL,
        prior=prior,
        updates=updates,
        sealed=now.isoformat(),
    )
