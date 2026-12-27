"""Independent arithmetic from the frozen source rows. No language model."""

from decimal import Decimal
from datetime import date, timedelta
import re
from .feeds import LANES

D = lambda x: Decimal(str(x))
SPREAD = "US Gulf diesel less Brent"
CODES = dict(
    zip(
        [
            "US Gulf diesel",
            "Brent",
            "WTI",
            "US distillate exports",
            SPREAD,
            "Brent less WTI",
            *LANES,
        ],
        [
            "diesel",
            "brent",
            "texas",
            "exports",
            "spread",
            "crude",
            "gibraltar",
            "dover",
            "suez",
            "mandeb",
            "cape",
            "hormuz",
        ],
    )
)


def direction(n):
    return "rising" if n > 0 else "falling" if n < 0 else "flat"


def audit(b):
    def series(src, k=None):
        row = b["observations"][src]
        if row["status"] != "current":
            raise ValueError(src)
        return {
            day: D(val)
            for day, val in row["data"][k or src].items()
            if day <= b["sealed"][:10]
        }

    facts = {}
    for m in b["metrics"]:
        label = m["label"]
        code = CODES[label]
        if code in facts:
            raise ValueError("duplicate metric")
        if label in LANES:
            raw = series("PortWatch", label)

            def window(end):
                return [
                    (date.fromisoformat(end) - timedelta(days=i)).isoformat()
                    for i in range(7)
                ]

            end = max(raw)
            base = (date.fromisoformat(end) - timedelta(days=7)).isoformat()
            values = {d: sum(raw[k] for k in window(d)) for d in (base, end)}
            unit = "tankers / 7d"
        else:
            unit = {"exports": "kb/d", "diesel": "$/gal"}.get(code, "$/bbl")
            if code in ("crude", "spread"):
                br = series("Brent")
                product = series("Diesel" if code == "spread" else "WTI")
                values = {
                    d: product[d] * 42 - br[d]
                    if code == "spread"
                    else br[d] - product[d]
                    for d in br.keys() & product.keys()
                }
            else:
                values = series(
                    {
                        "diesel": "Diesel",
                        "brent": "Brent",
                        "texas": "WTI",
                        "exports": "Exports",
                    }[code]
                )
            dates = sorted(values)
            base, end = dates[-2 if code == "exports" else -6], dates[-1]
        a, z = values[base], values[end]
        if (m["base"], m["end"], m["unit"], D(m["value"]), D(m["change"])) != (
            base,
            end,
            unit,
            z,
            z - a,
        ):
            raise ValueError("mismatched " + code)
        facts[code] = dict(
            label=label,
            unit=unit,
            base=base,
            end=end,
            previous=float(a),
            level=float(z),
            change=float(z - a),
            trend=direction(z - a),
        )
    return facts


def line(f):
    return (
        f"{f['label']} {f['trend']} · {f['previous']:g} to {f['level']:g} {f['unit']} "
        f"({f['change']:+g}) · {f['base']} to {f['end']}"
    )


# Narrow language screen for the legacy hypothesis. Ambiguous wording is not certified.
UP = (
    r"\b(increas\w*|rose|ris\w*|widen\w*|expand\w*|strengthen\w*|grew|higher|gain\w*)\b"
)
DOWN = r"\b(decreas\w*|fell|fall\w*|narrow\w*|declin\w*|contracted|shrinking|weaken\w*|lower|drop\w*)\b"


def direction_flags(text, facts):
    flags = []
    for clause in re.split(r"[.;?!]|\b(?:while|but|whereas)\b", text.lower()):
        if re.search(
            r"\b(if|unless|should|would|could|will|might|were to|next release)\b",
            clause.split(" may ")[0],
        ):
            continue
        if (
            "diesel" in clause
            and "brent" in clause
            and re.search(
                r"relative|differential|spread|versus|less brent|against|crack", clause
            )
        ):
            code = "spread"
        elif (
            "brent" in clause
            and "texas" in clause
            and re.search(r"spread|less|differential", clause)
        ):
            code = "crude"
        else:
            matches = [
                k
                for k in facts
                if k not in ("spread", "crude") and re.search(r"\b" + k + r"\b", clause)
            ]
            if len(matches) != 1:
                continue
            code = matches[0]
        if code not in facts:
            continue
        up, down = re.search(UP, clause), re.search(DOWN, clause)
        if bool(up) == bool(down):
            continue
        if facts[code]["trend"] != ("rising" if up else "falling"):
            flags.append("Direction conflict · " + line(facts[code]))
    return flags


AMOUNT = re.compile(
    r"\d|[$%€£]|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|double\w*|tripl\w*|half|quarter|percent\w*|twice)\b",
    re.I,
)


def check(reply, facts):
    invalid = []
    if "Signal" in reply:
        f = facts.get(reply["Signal"].strip().lower())
        if not f:
            invalid.append("Unknown evidence reference")
        elif reply.get("Trend", "").strip().lower() != f["trend"]:
            invalid.append("Direction conflict · " + line(f))
    for k, v in reply.items():
        if k in ("Signal", "Trend"):
            continue
        words = re.sub(
            r"\b(?:one|two|three) (?:mechanisms?|explanations?|scenarios?|possibilities|hypotheses|hypothesis|arguments?|cases?|interpretations?|factors?|signals?|alternatives?|views?|reasons?|sides?)\b",
            "",
            v,
            flags=re.I,
        )
        if AMOUNT.search(words):
            invalid.append("Unsupported quantity in " + k)
        if k not in ("Falsifier", "Next"):
            invalid.extend(direction_flags(v, facts))
    return list(dict.fromkeys(invalid))
