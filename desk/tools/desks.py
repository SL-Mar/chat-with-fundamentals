"""Read local observations and run the three research desks. No broker, no paid API."""

import argparse
import datetime as dt
import fcntl
import http.client
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from contextlib import closing, ExitStack
from dataclasses import replace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(ROOT / "engines"),
    str(ROOT / "engines/shipping"),
    str(ROOT / "support"),
    str(ROOT / "tools"),
]
from baskets import baskets, BASKET_SIZE
from digest import (
    active_evaluation,
    desk_dir,
    shipping_test,
    grade_published,
    ZONE_PARIS,
)
from paper_fund import config, cycle, demo, floor, market, sessions
from paper_fund.lake import Lake
from paper_fund.journal import Journal
from paper_fund.desk.ledger import Ledger

HOME = (
    Path(os.environ.get("SLMAR_QUANT_HOME", Path.home() / ".local/share/slmar-quant"))
    / "research"
)
DESKS = HOME / "desks"
USD = 100_000


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def write(path, data):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as f:
        json.dump(data, f, allow_nan=False, separators=(",", ":"))
    Path(f.name).replace(path)


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)


def fx_rate():
    with closing(readonly(HOME / "desk.sqlite")) as db:
        item = json.loads(
            db.execute("SELECT value FROM feed WHERE key='snapshot'").fetchone()[0]
        )
    rate = float(item["fx"])
    if not (0.1 < rate < 10):
        raise ValueError("Invalid USD per EUR")
    return rate, dt.date.fromisoformat(item["fx_date"]).isoformat()


def reference_close(name, days, period):
    # A late import of older data may improve the setup, never earn a pre-start return.
    zone, opening, _ = sessions.VENUES[name]
    at = dt.datetime.fromisoformat(period["at"]).astimezone(ZoneInfo(zone))
    cutoff = at.date() + dt.timedelta(days=int(at.time() >= opening))
    return max(d for d in days if d < cutoff.isoformat())


def generate(name, settings, synthetic=False, *, new_period=None):
    fr = name == "fr"
    active = {} if synthetic else active_evaluation(HOME)
    period = new_period or active
    path = (
        (ROOT / "ui" / ("fr-demo.json" if fr else "quantcity-demo.json"))
        if synthetic
        else desk_dir(HOME, name, active) / (name + ".json")
    )
    old = json.loads(path.read_bytes()) if path.is_file() and not synthetic else {}
    if not fr:
        rate, day = 1.0, None
    elif synthetic:
        rate, day = 1.1, "invented"
    elif period or old:
        basis = period or old
        rate, day = basis["usdPerEuro"], basis["rateDate"]
    else:
        rate, day = fx_rate()
    start = round(USD / rate, 2)
    with tempfile.TemporaryDirectory(prefix="sq-paper-") as tmp:
        tmp = Path(tmp)
        spec = (ROOT / "engines/funds" / (name + ".toml")).read_text()
        if synthetic:
            demo.build(tmp, shocks=fr)
            if fr:
                with closing(sqlite3.connect(tmp / "lake.sqlite")) as db, db:
                    db.execute("UPDATE bars SET code='CAC' WHERE code='SPY'")
                    db.execute(
                        "UPDATE series SET name='FR10Y.GBOND' WHERE name='US10Y.GBOND'"
                    )
            else:
                spec = demo.FUND
        else:
            source = Path(settings[name]).expanduser()
            with closing(readonly(source)) as src:
                latest = src.execute("SELECT max(date) FROM sessions").fetchone()[0]
                if not latest or (old and latest < old["through"]):
                    raise ValueError("Regressed feed")
                if (
                    not new_period
                    and old
                    and old.get("evaluation") == period.get("id")
                    and latest == old["through"]
                    and old.get("budget") == USD
                    and old.get("version") == 3
                ):
                    return old
                with closing(sqlite3.connect(tmp / "lake.sqlite")) as db:
                    src.backup(db)
        f = tmp / "fund.toml"
        f.write_text(spec.replace("capital = 100000", "capital = " + str(start)))
        fund = config.load(f)
        lake = Lake(tmp / "lake.sqlite")
        days = [d for d, in lake.db.execute("SELECT date FROM sessions ORDER BY date")]
        lake.close()
        if len(days) < 20:
            raise ValueError("Insufficient sessions")
        if period:
            first = reference_close(name, days, period)
            if new_period and first != days[-1]:
                raise ValueError("Check the clock and the market dates before starting")
            if (
                not new_period
                and old
                and old["first"] != first
                and (old["first"] > first or old["first"] != old["through"])
            ):
                raise ValueError("Opening reference changed after settlement")
            fund = replace(fund, fund_at_open=True)
        else:
            first = days[-60] if synthetic else old["first"] if old else days[-1]
        if not synthetic and first not in days:
            raise ValueError("Start no longer covered")
        cycle.simulate(fund, tmp, first, days[-1], "book")
        entries = Journal(tmp / "book/journal.jsonl").entries()
        latest = entries[-1]["cycle"]
        if latest != days[-1] or entries[-1]["kind"] == "cycle.stopped":
            raise ValueError(
                "Research halted at " + latest + " " + str(entries[-1]["body"].keys())
            )
        lake = Lake(tmp / "lake.sqlite")
        ledger = Ledger(tmp / "book/ledger.sqlite")
        try:
            navs = ledger.navs()
            index = market.proxy_curve(lake, fund.benchmark, [d for d, _ in navs])
            stats = {e["kind"]: e["body"] for e in entries if e["cycle"] == latest}
            risk = stats.get("risk.decision", {})
            picks, shorts = baskets(
                lake,
                fund,
                days,
                risk,
                navs[-1][1],
                ledger.cash(),
                fr,
                ledger.positions(),
            )
            # Keep the last market move separate from the evaluation's zero baseline.
            daily = market.proxy_curve(lake, fund.benchmark, days[-2:])
            closes = sorted(daily)
            move = (
                100 * (daily[closes[-1]] / daily[closes[-2]] - 1)
                if len(closes) >= 2 and closes[-1] == latest
                else None
            )
            if (
                len(navs) != len([d for d in days if d >= first])
                or navs[0] != (first, start)
                or (len(navs) == 1 and (ledger.positions() or ledger.cash() != start))
            ):
                raise ValueError("Unreconciled opening cash")
            data = dict(
                fund=name.upper(),
                currency=fund.market.currency,
                capital=start,
                budget=USD,
                usdPerEuro=rate,
                rateDate=day,
                mode="demo" if synthetic else "simulated",
                benchmark=fund.benchmark,
                index=index,
                steps=floor.steps(entries),
                first=first,
                through=latest,
                version=3,
                built=stamp(),
                insights=dict(
                    move=move,
                    week=round(
                        100
                        * market.total_returns(lake, [fund.benchmark], days[-6:]).get(
                            fund.benchmark, 0
                        ),
                        2,
                    ),
                    picks=picks,
                    shorts=shorts,
                    basketSize=BASKET_SIZE,
                    benchmarkClose=(
                        market.last_close(lake, fund.benchmark, latest)[1]
                        if move is not None
                        else None
                    ),
                    cash=round(ledger.cash(), 2),
                    verdict=risk.get("verdict"),
                    nav=round(navs[-1][1], 2),
                    navUSD=round(USD * (navs[-1][1] / start), 2),
                    brake=risk.get("brake"),
                ),
            )
        finally:
            ledger.close()
            lake.close()
        if period:
            data["evaluation"] = period["id"]
        if not new_period:
            write(path, data)
        return data


def start_evaluation(settings, now=None):
    """Publish a matched pair once per Paris date, leaving all older books in place."""
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    day = now.astimezone(ZONE_PARIS).date().isoformat()
    with ExitStack() as locks:
        for name in ("us", "fr", "digest"):
            lock = locks.enter_context((DESKS / (name + ".lock")).open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        active = active_evaluation(HOME)
        if active and active["id"] == day:
            return active
        if active and active["id"] > day:
            raise ValueError("Cannot backdate an evaluation")
        rate, rate_date = fx_rate()
        if rate_date > day:
            raise ValueError("Future exchange rate")
        period = dict(
            id=day,
            at=now.isoformat(timespec="seconds"),
            usdPerEuro=rate,
            rateDate=rate_date,
        )
        books = {
            name: generate(name, settings, new_period=period) for name in ("us", "fr")
        }
        for name, book in books.items():
            folder = desk_dir(HOME, name, period)
            write(folder / (name + ".json"), book)
            write(
                folder / (name + ".status"),
                dict(ok=True, at=stamp(), through=book["through"]),
            )
        # No reader sees either new book until both have passed the cash checks.
        write(DESKS / "evaluation.json", period)
        return period


def pilot_get(port, route):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=6)
    try:
        conn.request("GET", route)
        r = conn.getresponse()
        if r.status != 200:
            raise ValueError("Collector unavailable")
        return json.loads(r.read(3_000_000))
    finally:
        conn.close()


def shipping(settings):
    from slmar_quant.physical import investigate
    from slmar_quant.markets import GROUPS

    port = settings["shipping"]
    if port not in (8057, 8058):
        raise ValueError("Choose a local shipping collector")
    state = pilot_get(port, "/api")
    path = DESKS / "shipping.json"
    old = json.loads(path.read_bytes()) if path.is_file() else {}
    known = {x["brief"]["sealed"]: x for x in old.get("sessions", [])}
    sessions = []
    prev = []
    if not 0 < len(state["archive"]) <= 90:
        raise ValueError("Missing or excessive shipping history")
    for item in state["archive"]:
        slot = item["slot"]
        if type(slot) != int or not 0 <= slot <= 99:
            raise ValueError("Unknown shipping slot")
        packet = known.get(item["sealed"])
        if not packet:
            brief = pilot_get(port, "/brief/" + str(slot))
            if brief["slot"] != slot or brief["sealed"] != item["sealed"]:
                raise ValueError("Unmatched seal")
            for observation in brief["observations"].values():
                observation.pop("data", None)
            if "physical" not in brief:
                brief["physical"] = investigate(brief["metrics"], prev)
            brief.setdefault("marketNotes", [])
            brief.setdefault(
                "market",
                dict(
                    config=dict(mode="public", symbols=[]), rows=[], errors=[], calls=0
                ),
            )
            packet = dict(brief=brief, trace=pilot_get(port, "/trace/" + str(slot)))
        if not packet.get("committee") and slot in (state.get("committee") or {}).get(
            "slots", []
        ):
            committee = pilot_get(port, "/committee/" + str(slot))
            if committee and committee["sealed"] == item["sealed"]:
                packet["committee"] = committee
        m = packet["brief"]["market"]
        m.setdefault("groups", GROUPS)
        for k, v in (("years", 0), ("limit", 0), ("futures", [])):
            m["config"].setdefault(k, v)
        sessions.append(packet)
        prev = packet["brief"]["physical"] + prev
    if old and sessions[-1]["brief"]["sealed"] < old["through"]:
        raise ValueError("Older collection")
    state["protocol"].pop("build", None)
    for k, url in list(state["protocol"]["sources"].items()):
        if (
            not isinstance(url, str)
            or not url.startswith("https://")
            or "token=" in url.lower()
        ):
            state["protocol"]["sources"][k] = None
    for clips in [state["watch"]] + [i["brief"]["headlines"] for i in sessions]:
        for clip in clips:
            if not str(clip.get("url", "")).startswith(("https://", "http://")):
                clip["url"] = ""
    packet = dict(
        state=state,
        sessions=sessions,
        through=sessions[-1]["brief"]["sealed"],
        built=stamp(),
    )
    write(path, packet)
    with closing(
        sqlite3.connect(
            (HOME / "desk.sqlite").resolve().as_uri() + "?mode=rw", uri=True, timeout=10
        )
    ) as db:
        shipping_test(db, packet, dt.datetime.now(dt.timezone.utc))
    return packet


def closing_marks(name, source):
    # Capture closes only for previously issued ticker observations.
    with closing(
        sqlite3.connect(
            (HOME / "desk.sqlite").resolve().as_uri() + "?mode=rw", uri=True, timeout=10
        )
    ) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='sq_insights'"
        ).fetchone():
            return
        symbols = {
            pick["symbol"]
            for (body,) in db.execute(
                "SELECT body FROM sq_insights WHERE area=?", (name,)
            )
            for pick in json.loads(body)["picks"]
        }
        with closing(readonly(Path(source).expanduser())) as src, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS sq_marks(symbol TEXT,day TEXT,close REAL,PRIMARY KEY(symbol,day))"
            )
            for symbol in symbols:
                rows = src.execute(
                    "SELECT date,close FROM bars WHERE code=? AND volume>0 AND close>0 ORDER BY date DESC LIMIT 20",
                    (symbol.rsplit(".", 1)[0],),
                )
                db.executemany(
                    "INSERT OR IGNORE INTO sq_marks VALUES(?,?,?)",
                    ((symbol, day, value) for day, value in rows),
                )
        grade_published(db, name)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "job", choices=["us", "fr", "shipping", "digest", "demo", "start-evaluation"]
    )
    args = parser.parse_args()
    if args.job == "demo":
        for name in ("us", "fr"):
            result = generate(name, {}, True)
            print(
                name,
                len(result["steps"]),
                result["capital"],
                result["insights"]["verdict"],
                len(result["insights"]["picks"]),
            )
        from digest import insight_card

        cards = []
        for area, src in (
            ("fr", "fr-demo"),
            ("us", "quantcity-demo"),
            ("shipping", "shipping-demo"),
        ):
            book = json.loads((ROOT / "ui" / (src + ".json")).read_bytes())
            if area == "shipping":
                book["through"] = book["sessions"][-1]["brief"]["sealed"]
            cards.append(
                insight_card(area, book, dt.datetime.now(dt.timezone.utc), sample=True)
            )
            if area != "shipping":
                cards.append(
                    insight_card(
                        area,
                        book,
                        dt.datetime.now(dt.timezone.utc),
                        sample=True,
                        short=True,
                    )
                )
        write(ROOT / "ui/demo-digest.json", cards)
        return
    DESKS.mkdir(parents=True, mode=0o700, exist_ok=True)
    name = args.job
    if name == "start-evaluation":
        cfg = json.loads((HOME / "desks.json").read_bytes())
        period = start_evaluation(cfg)
        print("Evaluation", period["id"], "· US and FR each start at USD 100,000")
        return
    with (DESKS / (name + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder = (
            desk_dir(HOME, name, active_evaluation(HOME))
            if name in ("us", "fr")
            else DESKS
        )
        status = folder / (name + ".status")
        try:
            cfg = json.loads((HOME / "desks.json").read_bytes())
            if name == "digest":
                from digest import scheduled

                result = scheduled(HOME)
            else:
                result = shipping(cfg) if name == "shipping" else generate(name, cfg)
            if name in ("us", "fr"):
                closing_marks(name, cfg[name])
            write(status, dict(ok=True, at=stamp(), through=result["through"]))
            print(name, "ready", result["through"])
        except Exception as e:
            write(status, dict(ok=False, at=stamp(), reason=type(e).__name__))
            raise


if __name__ == "__main__":
    main()
