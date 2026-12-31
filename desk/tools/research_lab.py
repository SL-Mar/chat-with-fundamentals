"""Offline research entry point. Reads only local inputs and never starts a broker session."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date
import gzip
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

ENGINES = Path(__file__).resolve().parents[1] / "engines"
sys.path.insert(0, str(ENGINES))


def membership_rows(path: Path, area: str, universe: str, end: str | None):
    """Read the same saved daily bars as CWF. Hourly rows and IBKR are never inputs."""
    suffix = ".US" if area == "us" else ".PA"
    with closing(
        sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("BEGIN")
        if db.execute("SELECT area FROM sets WHERE id=?", (universe,)).fetchone() != (
            area,
        ):
            raise ValueError("Check the CWF universe ID and market.")
        query = """
          SELECT m.symbol, coalesce(m.sector, ''), d.data
          FROM members m LEFT JOIN series_data d ON m.symbol=d.symbol AND d.kind='D'
          WHERE m.universe=? ORDER BY m.position
        """
        rows = []
        for ticker, sector, blob in db.execute(query, (universe,)):
            if (
                not isinstance(ticker, str)
                or not ticker.endswith(suffix)
                or not isinstance(blob, bytes)
                or not blob
            ):
                raise ValueError(
                    "Missing or mismatched daily series. Review CWF coverage first."
                )
            with gzip.GzipFile(fileobj=io.BytesIO(blob)) as stream:
                raw = stream.read(32_000_001)
            if len(raw) > 32_000_000:
                raise ValueError("Daily series exceeds CWF limits.")
            # Keep the lookback and the following paper observation window bounded.
            bars = json.loads(raw)
            if (
                not isinstance(bars, list)
                or not bars
                or any(
                    not isinstance(row, list)
                    or len(row) < 4
                    or not isinstance(row[0], str)
                    for row in bars
                )
                or any(x[0] >= y[0] for x, y in zip(bars, bars[1:]))
            ):
                raise ValueError("Incomplete or unordered CWF daily bars.")
            if end:
                past = [r for r in bars if r[0] <= end][-180:]
                future = [r for r in bars if r[0] > end][:6]
                bars = past + future
            if len(rows) >= 5000:
                raise ValueError("Choose a universe with at most 5,000 members.")
            rows.append(
                dict(
                    symbol=ticker[:-3], sector=sector, rows=[r[:4] for r in bars[-186:]]
                )
            )
    return rows


def screen(args):
    market = "US" if args.market == "us" else "PA"
    source, rows = "demo", None
    if args.csv:
        if args.csv.stat().st_size > 64_000_000:
            raise ValueError("Input exceeds the 64 MB CSV limit.")
        source, rows = "csv", args.csv.read_text(encoding="utf-8")
    if args.views:
        source = "cwf"
        rows = membership_rows(
            args.views, args.market, args.universe or args.market, args.as_of
        )
    packet = dict(
        market=market, source=source, rows=rows, members=args.top, asOf=args.as_of
    )
    cmd = ["node", str(ENGINES / "membership/screen.cjs")]
    proc = subprocess.run(
        cmd,
        text=True,
        input=json.dumps(packet, allow_nan=False),
        capture_output=True,
        env={"PATH": os.environ.get("PATH", os.defpath)},
    )
    if proc.returncode:
        raise ValueError(proc.stderr.strip()[:300])
    return json.loads(proc.stdout)


def study(args):
    if args.action == "screen":
        return screen(args)
    if args.action == "scorecard":
        from paper_fund import scorecard

        if not args.journal.is_file():
            raise ValueError("Missing paper journal.")
        return scorecard.compare(
            args.market,
            scorecard.read_book(args.journal, args.market),
            args.end,
            scorecard.references(args.benchmarks),
        )
    if args.action == "lean":
        from eodhd_lean_lake.build import MARKETS
        from eodhd_lean_lake.universe import build_universe

        market = MARKETS[args.market]
        if not (args.data / "equity" / market.lean / "daily").is_dir():
            raise ValueError("Missing LEAN daily data.")
        args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
        paths = build_universe(
            args.data,
            market.lean,
            args.top,
            args.start,
            workers=args.workers,
            output=args.out,
        )
        return json.loads(paths["report"].read_text())
    from paper_fund import config, walkforward

    if (
        not (args.state / "lake.sqlite").is_file()
        or not args.start < args.test <= args.end
    ):
        raise ValueError(
            "Check the paper lake and chronological training and test dates."
        )
    fund = config.load(ENGINES / "funds" / (args.market + ".toml"))
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    report = walkforward.assess(
        fund, args.state, args.start, args.test, args.end, args.workers, output=args.out
    )
    (args.out / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    return {k: v for k, v in report.items() if k != "series"}


def iso(s):
    return date.fromisoformat(s).isoformat()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    equity = subs.add_parser(
        "screen", help="SLMar Quant eligibility and paper observation"
    )
    one = equity.add_mutually_exclusive_group(required=True)
    one.add_argument("--demo", action="store_true", help="Fictional practice market")
    one.add_argument(
        "--csv", type=Path, help="SLMar Quant Community CSV with listing status"
    )
    one.add_argument("--views", type=Path, help="Read a CWF views.sqlite file")
    equity.add_argument(
        "--universe", help="Current CWF universe ID, defaults to market"
    )
    equity.add_argument(
        "--as-of", type=iso, help="Historical screen date for a paper observation"
    )
    lean = subs.add_parser("lean", help="Historical and surviving LEAN membership")
    lean.add_argument("--data", type=Path, required=True)
    walk = subs.add_parser("walk", help="QuantCity walk-forward paper study")
    walk.add_argument(
        "--state", type=Path, required=True, help="Folder containing lake.sqlite"
    )
    walk.add_argument("--test", type=iso, required=True)
    score = subs.add_parser(
        "scorecard", help="Compare continuous paper NAV with dated index returns"
    )
    score.add_argument("--journal", type=Path, required=True)
    score.add_argument("--benchmarks", type=Path, required=True)
    for command in (equity, lean, walk, score):
        command.add_argument("--market", choices=("us", "fr"), required=True)
    for command in (walk, score):
        command.add_argument("--end", type=iso, required=True)
    for command in (equity, lean):
        command.add_argument("--top", type=int, default=150)
    for command in (lean, walk):
        command.add_argument("--workers", type=int, choices=range(1, 9), default=2)
        command.add_argument("--start", type=iso, required=True)
        command.add_argument(
            "--out", type=Path, required=True, help="New private output folder"
        )
    args = parser.parse_args()
    if not 1 <= getattr(args, "top", 1) <= 5000:
        parser.error("Choose a size from 1 to 5,000.")
    try:
        print(json.dumps(study(args), indent=2, allow_nan=False))
    except (ValueError, sqlite3.Error, OSError, EOFError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
