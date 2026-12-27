"""One-time, local migration. Only JSON replays with the collector's digest are accepted."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def migrate(dest, database, books):
    os.umask(0o077)
    if Path(__file__).resolve().parents[1] in dest.resolve().parents:
        raise ValueError("Keep the private store outside the source tree.")
    dest.mkdir(parents=True, mode=0o700, exist_ok=True)
    if database:
        path = dest / "desk.sqlite"
        if path.exists():
            raise ValueError("An existing Quant database will never be overwritten.")
        with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as src:
            tables = {
                r[0]
                for r in src.execute(
                    "select name from sqlite_master where type='table'"
                )
            }
            if not {"series", "calls", "instruments", "mode", "ot_messages"} <= tables:
                raise ValueError(
                    "Select the research archive from your local trading terminal."
                )
            tmp = dest / ("import-" + os.urandom(8).hex() + ".sqlite")
            with sqlite3.connect(tmp) as db:
                src.backup(db)
                if db.execute("pragma integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Import failed integrity check")
            db.close()
            os.link(tmp, path)
            tmp.unlink()
    if books:
        root = dest / "floors"
        root.mkdir(mode=0o700, exist_ok=True)
        manifest = json.loads((books / "snapshot.json").read_bytes())["floors"]
        for key in ("us", "fr", "us-ai", "us-sim", "fr-sim", "us-ai-sim"):
            if key not in manifest:
                continue
            src = books / (key + ".json")
            if src.is_symlink() or src.stat().st_size > 24_000_000:
                raise ValueError("Invalid book path or size.")
            raw = src.read_bytes()
            data = json.loads(raw)
            if digest(data) != manifest[key] or not data.get("steps"):
                raise ValueError("Invalid replay version")
            target = root / src.name
            if target.exists():
                if target.read_bytes() == raw:
                    continue
                raise ValueError(
                    "This book is already installed. Use a new private data folder for another version."
                )
            with target.open("xb") as f:
                f.write(raw)
    print("Private migration complete. The original files were left in place.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--database", type=Path)
    p.add_argument("--books", type=Path)
    args = p.parse_args()
    migrate(
        Path(os.getenv("SLMAR_QUANT_HOME", Path.home() / ".local/share/slmar-quant"))
        / "research",
        args.database,
        args.books,
    )
