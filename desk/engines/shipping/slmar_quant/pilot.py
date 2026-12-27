"""SLMar Quant, bounded local research run. Single writer, append-only compressed releases."""

import gzip, json, os, time, traceback, shutil, hashlib
from pathlib import Path
from http.server import BaseHTTPRequestHandler
from concurrent.futures import ThreadPoolExecutor
from .feeds import DAY, NEWS, URL, utc, stamp, collect, datetime, timedelta
from .desks import analyse, scores, clips
from statistics import mean
from . import board_events as board
from . import committee, markets, analyst, physical
from .desks import current, metrics, predict, changed

BASE = Path(__file__).resolve().parent
ROOT = Path.home() / ".slmar-quant" / "community"
PORT = 8058
LOCAL = f"127.0.0.1:{PORT}"
HOUR = timedelta(hours=1)
STATUS = "Starting"
RULES = [
    "Run for exactly 720 hours from first launch. Two brief slots per 24 hours, with an hourly news scan. Missed slots stay missing. No backfill.",
    "For Gibraltar and Dover predict tomorrow’s total tanker count using the last six matching weekdays. Freeze the first forecast per UTC target and lane. Benchmark against the mean of the last 28 available observations.",
    "Use the first PortWatch value collected after the target day ends. Pending observations stay unscored at cutoff. Compare mean absolute error in tankers on identical pairs. Counts include all tanker classes.",
    "Review all briefs for source support, new information, and a specific useful next check. Record a verdict in the local review log. Do not infer success from absent reviews.",
    "Review separately the number of complete five-desk briefs, data gaps, error against baseline and owner feedback. No automatic approval, trading or publication.",
]


def encode(x):
    return json.dumps(
        x, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def save(path, obj):
    data = encode(obj)
    if path.suffix == ".gz":
        data = gzip.compress(data, mtime=0)
    tmp = path.with_suffix(".partial")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read(path):
    if path.suffix == ".gz":
        return json.loads(gzip.decompress(path.read_bytes()))
    return json.loads(path.read_bytes())


def init(cfg, enable_model):
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = ROOT / "protocol.json"
    if not file.exists():
        start = utc()
        fingerprint = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [
                BASE / n
                for n in (
                    "pilot.py",
                    "feeds.py",
                    "desks.py",
                    "analyst.py",
                    "markets.py",
                    "physical.py",
                    "committee.py",
                    "committee_audit.py",
                    "__main__.py",
                )
            ]
        }
        save(
            file,
            dict(
                market=cfg,
                model=analyst.MODEL if enable_model else None,
                start=start.isoformat(),
                end=(start + 30 * DAY).isoformat(),
                rules=RULES,
                build=fingerprint,
                sources=URL,
            ),
        )
    return read(file)


def slot(p, now):
    if now >= datetime.fromisoformat(p["end"]):
        return None
    h = (now - datetime.fromisoformat(p["start"])) // HOUR
    return h if 0 <= h < 720 else None


def records():
    return [read(p) for p in sorted(ROOT.glob("brief-*.gz"))]


def lastscan():
    return max(ROOT.glob("watch-*.gz"), default=None)


def scan(keys):
    with ThreadPoolExecutor(5) as pool:
        return dict(zip(keys, pool.map(collect, keys)))


def summary(reports):
    ledger = scores(reports)
    paired = [r for r in ledger if "actual" in r]

    def err(k):
        return (
            round(mean(abs(r[k] - r["actual"]) for r in paired), 2) if paired else None
        )

    return dict(
        briefs=len(reports),
        complete=sum(len(r["notes"]) == 5 for r in reports),
        scored=len(paired),
        pending=len(ledger) - len(paired),
        mae=err("estimate"),
        benchmark=err("baseline"),
        missing=[i for i in range(60) if i not in {r["slot"] for r in reports}],
        unavailable={
            k: sum(r["observations"][k]["status"] != "current" for r in reports)
            for k in URL
        },
        forecasts=ledger,
    )


def finish(protocol):
    dest = ROOT / "assessment.json"
    if dest.exists():
        return
    reports = records()
    evidence = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(ROOT.glob("*.gz"))
    }
    save(
        dest,
        dict(
            protocol=protocol,
            closed=stamp(),
            results=summary(reports),
            files=evidence,
            findings=[
                dict(
                    slot=r["slot"], at=r["sealed"], notes=r["notes"], errors=r["errors"]
                )
                for r in reports
            ],
            decision="Closed for owner review. No automatic verdict.",
        ),
    )


def cycle(protocol):
    global STATUS
    h = slot(protocol, utc())
    if h is None:
        if stamp() >= protocol["end"]:
            finish(protocol)
            STATUS = "Closed for review"
        return
    if (
        shutil.disk_usage(ROOT).free < 1024**3
        or sum(p.stat().st_size for p in ROOT.glob("*") if p.is_file()) > 64 * 1024**2
    ):
        STATUS = "Paused for disk reserve"
        return
    path = ROOT / f"brief-{h // 12:02}.gz"
    watch = ROOT / f"watch-{h:03}.gz"
    if not path.exists():
        STATUS = "Collecting public evidence"
        board.start(h // 12)
        obs = scan(list(URL))
        board.event("checks", "collected")
        if slot(protocol, utc()) is None:
            return
        if not watch.exists():
            save(watch, {k: obs[k] for k in NEWS})
        prior = records()
        STATUS = "Local desk review"
        previous = prior[-1] if prior else {}
        market = markets.collect(protocol["market"], ROOT, utc())
        context = markets.readout(market)
        if protocol["model"]:
            report = analyse(obs, None, previous, context)
        else:
            data = current(obs)
            points = metrics(data)
            report = dict(
                observations=obs,
                metrics=points,
                updates=changed(points, previous),
                headlines=clips(obs),
                forecasts=predict(data, utc()),
                notes={},
                errors=[],
                model=None,
                prior="",
                sealed=stamp(),
            )
        report.update(
            market=market,
            marketNotes=context,
            physical=physical.investigate(
                report["metrics"],
                [row for old in reversed(prior) for row in old.get("physical", [])],
            ),
        )
        n = slot(protocol, utc())
        if n is None or n // 12 != h // 12:
            return
        report.update(slot=h // 12)
        save(path, report)
        board.event("archive", "sealed")
        try:
            save(
                ROOT / f"board-{h // 12:02}.gz",
                dict(board.snapshot(), sealed=report.get("sealed")),
            )
        except OSError:
            traceback.print_exc()
        finally:
            board.clear()
    elif not watch.exists():
        STATUS = "Screening headlines"
        obs = scan(NEWS)
        if slot(protocol, utc()) == h:
            save(watch, obs)
    STATUS = "On watch"


def scheduler(protocol):
    global STATUS
    while True:
        try:
            try:
                cycle(protocol)
            finally:
                board.clear()
            if STATUS in ("On watch", "Closed for review"):

                def show(role):
                    global STATUS
                    STATUS = "Committee · " + role
                    if not board.snapshot():
                        board.start(-1)
                    board.event(role, "reviewing")

                previous = STATUS
                try:
                    committee.tick(ROOT, show)
                finally:
                    STATUS = previous
                    board.clear()
            if (ROOT / "assessment.json").exists():
                break
        except Exception as e:
            STATUS = "Retry pending · " + type(e).__name__
        time.sleep(20)


def overview(protocol):
    reports = records()
    p = lastscan()
    feed = read(p) if p else {}
    prev = (
        read(max(q for q in ROOT.glob("watch-*.gz") if q < p))
        if p
        and p.name != "watch-000.gz"
        and any(q < p for q in ROOT.glob("watch-*.gz"))
        else {}
    )
    titles = {n["title"] for n in clips(prev)}
    try:
        separate = committee.comparison(ROOT)
        issue = None
    except (ValueError, OSError, KeyError, EOFError):
        separate = None
        issue = (
            "Committee record integrity check failed. Only the baseline is available."
        )
    return dict(
        protocol=protocol,
        status=issue or STATUS,
        committee=separate,
        now=stamp(),
        hour=slot(protocol, utc()),
        score=summary(reports),
        closed=(ROOT / "assessment.json").exists(),
        watch=[dict(n, new=n["title"] not in titles) for n in clips(feed)],
        checked={k: (r["at"], r.get("error")) for k, r in feed.items()},
        reviews=[read(f) for f in sorted(ROOT.glob("review-*.json"))],
        archive=[
            dict(slot=r["slot"], sealed=r["sealed"], count=len(r["notes"]))
            for r in reports
        ],
    )


def handler(protocol):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def common(self):
            return self.headers.get("Host") == LOCAL and self.headers.get(
                "Sec-Fetch-Site", "none"
            ) in ("same-origin", "none")

        def send(self, data, kind="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            )
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self.common():
                return self.send_error(403)
            if self.path == "/":
                return self.send(
                    encode(
                        {
                            "source": "Local Atlantic tanker collector",
                            "board": "Open Shipping in SLMar Quant.",
                        }
                    )
                )
            if self.path == "/floor":
                return self.send(encode(dict(status=STATUS, live=board.snapshot())))
            if (
                self.path.startswith("/trace/")
                and self.path[7:].isdigit()
                and len(self.path) <= 9
            ):
                p = ROOT / f"board-{int(self.path[7:]):02}.gz"
                return self.send(encode(read(p) if p.exists() else {}))
            if (
                self.path.startswith("/committee/")
                and self.path[11:].isdigit()
                and len(self.path) <= 13
            ):
                return self.send(encode(committee.case(ROOT, int(self.path[11:]))))
            if (
                self.path == "/committee/assessment.json"
                and (ROOT / "committee/assessment.json").exists()
            ):
                return self.send((ROOT / "committee/assessment.json").read_bytes())
            if self.path == "/api":
                return self.send(encode(overview(protocol)))
            if self.path == "/assessment.json" and (ROOT / "assessment.json").exists():
                return self.send((ROOT / "assessment.json").read_bytes())
            if (
                self.path.startswith("/brief/")
                and self.path[7:].isdigit()
                and len(self.path) <= 9
            ):
                p = ROOT / f"brief-{int(self.path[7:]):02}.gz"
                if p.exists():
                    return self.send(encode(read(p)))
            self.send_error(404)

        def do_POST(self):
            if (
                not self.common()
                or self.headers.get("Origin") != "http://" + LOCAL
                or self.path != "/review"
                or self.headers.get("Content-Type") != "application/json"
            ):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError()
                a = json.loads(self.rfile.read(size))
                n = a["slot"]
                if (
                    type(n) != int
                    or not (ROOT / f"brief-{n:02}.gz").exists()
                    or a["rating"] not in ["Useful", "Routine", "Unsupported"]
                    or not isinstance(a["note"], str)
                    or len(a["note"]) > 500
                ):
                    raise ValueError()
                arm = a.get("arm", "baseline")
                if arm not in ("baseline", "committee"):
                    raise ValueError()
                if arm == "committee" and not committee.case(ROOT, n):
                    raise ValueError()
                directory = ROOT / "committee" if arm == "committee" else ROOT
                save(
                    directory / f"review-{time.time_ns()}.json",
                    dict(slot=n, at=stamp(), rating=a["rating"], note=a["note"]),
                )
                self.send(b"{}")
            except (ValueError, TypeError, KeyError):
                self.send_error(400)

    return Handler
