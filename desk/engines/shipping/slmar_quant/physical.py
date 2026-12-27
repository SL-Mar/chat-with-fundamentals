"""Separate observations, testable questions and missing evidence."""


def investigate(metrics, previous):
    points = {m["label"]: m for m in metrics}
    out = []
    g, d = points.get("Gibraltar Strait"), points.get("Dover Strait")
    if g and d and g["end"] == d["end"] and g["base"] == d["base"]:
        diverge = g["change"] * d["change"] < 0
        out.append(
            dict(
                title="Corridors diverged" if diverge else "Corridor comparison",
                facts=f"Weekly tanker transits changed by {g['change']:+g} at Gibraltar and {d['change']:+g} at Dover through {g['end']}.",
                limit="These counts combine inbound and outbound traffic across tanker classes. They cannot establish a shift in MR destinations.",
                question="Do the corridors move in opposite directions in the next complete, non-overlapping week?",
                key="corridors",
                asof=g["end"],
                test=diverge,
            )
        )
    diesel, brent, spread = (
        points.get(k) for k in ["US Gulf diesel", "Brent", "US Gulf diesel less Brent"]
    )
    if (
        spread
        and diesel
        and brent
        and all(
            m["base"] == spread["base"] and m["end"] == spread["end"]
            for m in (diesel, brent)
        )
    ):
        driver = ""
        if diesel["change"] < 0 and brent["change"] < 0 and spread["change"] > 0:
            driver = " Both fell. A steeper fall in Brent widened the spread despite cheaper diesel."
        elif diesel["change"] > 0 and brent["change"] > 0 and spread["change"] < 0:
            driver = " Both rose. Brent rose faster, narrowing the spread despite more expensive diesel."
        out.append(
            dict(
                title="Product spread",
                facts=f"From {spread['base']} to {spread['end']}, diesel moved {42 * diesel['change']:+.3f} USD/bbl and Brent {brent['change']:+.3f}. The spread changed by {spread['change']:+.3f} to {spread['value']:g} USD/bbl.{driver}",
                limit="A cross-location price spread omits freight, yields and terminal costs. It cannot establish refinery profit or cargo demand.",
                question="Is the next observed spread wider?",
                key="spread",
                asof=spread["end"],
                test=spread["value"],
            )
        )
    exports = points.get("US distillate exports")
    if exports:
        out.append(
            dict(
                title="Export supply",
                facts=f"US distillate exports were {exports['value']:,} kb/d through {exports['end']}, a change of {exports['change']:+g} kb/d.",
                limit="Cargo destination and vessel class remain unknown. Compare the export and crossing dates before linking them.",
                question="Does the next export observation exceed this level?",
                key="exports",
                asof=exports["end"],
                test=exports["value"],
            )
        )
    for row in out:
        prev = next((x for x in previous if x["key"] == row["key"]), None)
        if row["key"] == "corridors":
            # A desk publishes twice a day. Look past overlapping daily observations.
            prev = next(
                (
                    x
                    for x in previous
                    if x["key"] == "corridors" and x["asof"] == g["base"]
                ),
                prev,
            )
        if prev:
            if row["asof"] <= prev["asof"]:
                row["result"] = "Waiting for a later observation."
            elif row["key"] == "corridors" and g["base"] != prev["asof"]:
                row["result"] = (
                    "Waiting for a matching non-overlapping weekly interval."
                )
            else:
                passed = (
                    row["test"]
                    if row["key"] == "corridors"
                    else row["test"] > prev["test"]
                )
                row["result"] = f"Prior question from {prev['asof']} · " + (
                    "yes" if passed else "no"
                )
    return out
