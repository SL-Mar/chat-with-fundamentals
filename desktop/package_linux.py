"""Build the portable Linux archive from an explicit list of distribution files."""

import argparse
import gzip
import hashlib
import io
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import tomllib

from check_public import check

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dist"
TARGET = ROOT / "target" / "portable"
NOTICES = [
    "LICENSE.md",
    "NOTICE",
    "desk/ui/vendor/lightweight-charts/LICENSE",
    "desk/ui/vendor/lightweight-charts/NOTICE",
    "desk/ui/vendor/fontawesome/LICENSE.txt",
    "desk/engines/eodhd-lean-lake-LICENSE",
    "desk/engines/ibapi-LICENSE",
    "desk/engines/membership/LICENSE",
    "desk/engines/quantcity-LICENSE",
    "desk/engines/quantmar-LICENSE",
    "desk/engines/quantcity-THIRD_PARTY_NOTICES.md",
]
INTRO = """Chat with Fundamentals · Linux x86-64

Open CWF in the extracted folder. If your file manager asks, choose Run.
You can also run ./CWF in a terminal. The Rust executable starts on this
computer and opens your default browser. Keep its private address to yourself.

The experimental v3.1 station starts with saved EODHD prices. Open Workspace
for the classic interface, Chat, Views and first-time data setup. Click Station
to return. IB Live requires a separate connection to TWS or IB Gateway.
Use Quit CWF to stop the station.

Try the offline demo first. No accounts or model installation required.
Choose Use your own data to save a personal EODHD key. Type a ticker such as
AF.PA or AAPL.US into Chat and review the cost of a daily price import.
Open Universes for US 1000, FR 600 or a custom market-cap list. Update
shows the estimated credits first. Check coverage before confirming.
A green dot means the latest daily bar is present for every member.
Market briefing requests public quotes and headlines. Quotes may be delayed.
Set CWF_NO_QUOTES=1 before launching CWF to disable these background feeds.

Try "What are the 5 best candidates for swing trading in FR market tomorrow?"
in Chat or a company question. Check the closing date, then Why these? for
the figures and filters. This screen uses saved prices and requires no model.
For illustrated workflows see
https://github.com/SL-Mar/chat-with-fundamentals/blob/main/docs/WORKFLOWS.md

Scanner can turn plain English into rules with local Ollama. Review the
proposal, edit filters and freeze it as a tab. Replays use local prices.

Try “What are the five biggest French caps?” Review the Paris listing filter
and estimated credits before running the EODHD lookup. For other questions,
Ask data uses Ollama locally or offers an optional reviewed OpenRouter call.

An OpenRouter key is optional. Type a layout request and select AI View.
Try “Build a daily and weekly AAPL.US chart with the latest headlines.”
Check the prompt and the symbols before approving one paid request.
Choose Freeze as View to save the layout. Right-click to add a block.
Reopening a saved layout does not send another OpenRouter request.

Settings > Manage keys lets you change or remove local unencrypted keys.
Settings > Quit CWF stops this session. Closing the tab alone does not.
Your data is separate from this folder. CWF does not submit trades.
"""


def build(offline):
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise SystemExit("Build this package on x86-64 Linux.")
    env = os.environ.copy()
    # Do not embed local account or checkout paths from Rust source locations.
    paths = [ROOT, Path.home(), Path(env.get("CARGO_HOME", Path.home() / ".cargo"))]
    flags = [f"--remap-path-prefix={path}=/build/cwf" for path in paths]
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(flags)
    cmd = ["cargo", "build", "--locked", "--release", "--target-dir", str(TARGET)]
    if offline:
        cmd.append("--offline")
    subprocess.run(cmd, check=True, cwd=ROOT, env=env)
    binary = TARGET / "release" / "chat-with-fundamentals"
    if binary.is_symlink() or not binary.is_file():
        raise SystemExit("Missing release executable.")
    name = tomllib.loads((ROOT / "Cargo.toml").read_text())["package"]["version"]
    if (
        subprocess.check_output([binary, "--version"], text=True).strip()
        != "Chat with Fundamentals " + name
    ):
        raise SystemExit("Unexpected executable version.")
    files = {"CWF": binary.read_bytes(), "Start here.txt": INTRO.encode()}
    for notice in NOTICES:
        path = ROOT / notice
        if (
            not path.is_file()
            or path.is_symlink()
            or not path.resolve().is_relative_to(ROOT)
        ):
            raise SystemExit("Missing or linked notice.")
        files[notice] = path.read_bytes()
    for data in files.values():
        if any(os.fsencode(path) in data for path in paths if len(str(path)) > 3):
            raise SystemExit("A private build path appeared in the package.")
    check(files.items())
    OUT.mkdir(exist_ok=True)
    file = OUT / f"CWF-{name}-linux-x86_64.tar.gz"
    with (
        file.open("wb") as stream,
        gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as archive,
    ):
        for path, data in files.items():
            entry = tarfile.TarInfo(f"CWF-{name}/{path}")
            entry.mode = 0o755 if path == "CWF" else 0o644
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    with tarfile.open(file, "r:gz") as archive:
        assert len(archive.getmembers()) == len(files)
        for path, data in files.items():
            assert archive.extractfile(f"CWF-{name}/{path}").read() == data
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    file.with_suffix(file.suffix + ".sha256").write_text(f"{digest}  {file.name}\n")
    print(f"Verified {file.name} with {len(files)} files. SHA-256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--offline", action="store_true", help="Use locally cached dependencies only."
    )
    build(parser.parse_args().offline)
