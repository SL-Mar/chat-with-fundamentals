"""Quarter-hour cron entry. Do only the due, local jobs and leave other crontab entries intact."""

from pathlib import Path
import argparse, datetime as dt, fcntl, json, os, re, subprocess, sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "support"), str(ROOT / "tools")]
from market_test import read_plan, run_once
from digest import scheduled, ZONE_NY, ZONE_PARIS

BASE = Path(
    os.environ.get("SLMAR_QUANT_HOME", Path.home() / ".local/share/slmar-quant")
)
HOME = BASE / "research"
DESKS = HOME / "desks"
MARK = "# CWF local agent boards"


def due(now):
    paris = now.astimezone(ZONE_PARIS)
    ny = now.astimezone(ZONE_NY)
    work = []
    if (paris.hour, paris.minute) == (7, 0):
        work.append("fr")
    if (paris.hour, paris.minute) == (7, 15):
        work.append("us")
    if paris.minute == 30:
        work.append("shipping")
    if (paris.hour, paris.minute) == (9, 30):
        if paris.weekday() < 5 and (HOME / "opening.json").is_file():
            work.append("opening")
        work.append("paris")
    if (ny.hour, ny.minute) == (9, 30) and ny.weekday() < 5:
        work.append("ny")
    return work


def install():
    if (
        not re.fullmatch(r"/[A-Za-z0-9._/-]+", str(ROOT))
        or BASE != Path.home() / ".local/share/slmar-quant"
    ):
        raise ValueError("Check checkout location and default local data directory.")
    if not (HOME / "desks.json").is_file():
        raise ValueError("Configure local inputs first.")

    def read():
        r = subprocess.run(
            ["/usr/bin/crontab", "-l"],
            capture_output=True,
            env={**os.environ, "LC_ALL": "C"},
        )
        if r.returncode and b"no crontab for" not in r.stderr:
            raise RuntimeError("Cannot read the existing schedule.")
        return r.stdout

    old = read()
    entry = (
        "*/15 * * * * /usr/bin/python3 -I -B "
        + str(ROOT / "tools/desk_clock.py")
        + " >/dev/null 2>&1 "
        + MARK
    ).encode()
    if entry in old.splitlines():
        print("Schedule already installed.")
        return
    if MARK.encode() in old or b"# SLMar Quant local agent boards" in old:
        raise ValueError("A local board schedule already exists. Replace that entry first.")
    if read() != old:
        raise RuntimeError("Schedule changed.")
    new = old + (b"\n" if old and not old.endswith(b"\n") else b"") + entry + b"\n"
    subprocess.run(["/usr/bin/crontab", "-"], input=new, check=True)
    if read() != new:
        raise RuntimeError("Verify the saved schedule.")
    print("Added one entry. Read back the entire original schedule plus the new entry.")


def tick(now):
    env = dict(
        PATH="/usr/bin:/bin",
        HOME=str(Path.home()),
        LC_ALL="C.UTF-8",
        SLMAR_QUANT_HOME=str(BASE),
        SLMAR_QUANT_NO_AI="1",
    )
    jobs = sorted(due(now), key=lambda job: job == "shipping")
    results = {}
    for job in jobs:
        try:
            if job in ("paris", "ny"):
                plan = read_plan(DESKS, job, now)
                refresh = None
                if os.environ.get("SLMAR_QUANT_AUTO_CHECKS") == "1":
                    from risk_feed import refresh_risk

                    refresh = refresh_risk
                scheduled(
                    HOME,
                    job,
                    dt.datetime.now(dt.timezone.utc),
                    risk_refresh=refresh,
                    session_refresh=(
                        (lambda db, cards: run_once(db, cards, plan)) if plan else None
                    ),
                )
            else:
                cmd = ["/usr/bin/python3", "-I", "-B"]
                cmd += (
                    ["tools/paris.py"] if job == "opening" else ["tools/desks.py", job]
                )
                subprocess.run(
                    cmd,
                    check=True,
                    env=env,
                    cwd=ROOT,
                    timeout=80 if job == "shipping" else 600,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            results[job] = "ok"
        except Exception as e:
            results[job] = type(e).__name__
    if jobs:
        with (DESKS / "schedule.jsonl").open("a") as f:
            print(json.dumps(dict(at=now.isoformat(), jobs=results)), file=f)
    return results


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    DESKS.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.install:
        install()
    else:
        with (DESKS / "cron.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            jobs = tick(dt.datetime.now(dt.timezone.utc))
            if any(value != "ok" for value in jobs.values()):
                sys.exit(1)
