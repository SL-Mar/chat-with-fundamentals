"""Optional standalone input collector for the Shipping board."""

import argparse, os, sys, threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from . import pilot as p, markets, analyst, committee


def main():
    parser = argparse.ArgumentParser(prog="slmar-quant")
    parser.add_argument(
        "action", choices=["demo", "watch", "once", "view"], default="demo", nargs="?"
    )
    parser.add_argument("--port", type=int, default=8058)
    parser.add_argument(
        "--state", type=Path, default=Path.home() / ".slmar-quant" / "community"
    )
    parser.add_argument(
        "--markets", choices=["public", "starter", "research"], default="public"
    )
    parser.add_argument(
        "--symbols",
        nargs="+",
        help="Approved US symbols with .US suffix. VTI.US is always included.",
    )
    parser.add_argument("--years", type=int)
    parser.add_argument(
        "--budget",
        type=int,
        default=8,
        help="Maximum keyed HTTP requests per UTC day in this state directory",
    )
    parser.add_argument("--futures", nargs=2, metavar=("NEAR", "FAR"))
    parser.add_argument(
        "--ollama",
        action="store_true",
        help="Enable the installed local model for five analysts and committee",
    )
    parser.add_argument("--no-browser", action="store_true")
    a = parser.parse_args()
    if not 1024 <= a.port <= 65535:
        parser.error("Invalid local port")
    if a.action == "demo":
        if a.markets != "public" or a.ollama or a.symbols or a.futures:
            parser.error("Demo uses invented inputs only.")
        print("Open the Shipping tab in slmar-quant --demo web for a synthetic replay.")
        return
    os.umask(0o077)
    p.ROOT = a.state.expanduser().resolve()
    p.PORT = a.port
    p.LOCAL = "127.0.0.1:" + str(a.port)
    if a.action != "view":
        try:
            cfg = markets.plan(a.markets, a.symbols, a.years, a.budget, a.futures)
        except ValueError as e:
            parser.error(str(e))
        if a.markets != "public" and not os.getenv("EODHD_API_TOKEN", "").strip():
            parser.error(
                "Set EODHD_API_TOKEN locally or use public mode. No requests sent."
            )
        if a.ollama and not analyst.available():
            parser.error(
                "Start local Ollama with the selected model installed, or omit --ollama."
            )
    elif not (p.ROOT / "protocol.json").exists():
        parser.error("No saved research at this location.")
    p.ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = (p.ROOT / "community.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        parser.error(
            "State in use. Open its existing server or choose another state directory."
        )
    if a.action == "view":
        protocol = p.read(p.ROOT / "protocol.json")
        p.STATUS = "Archive"
    else:
        protocol = p.init(cfg, a.ollama)
        if protocol.get("market") != cfg or protocol.get("model") != (
            analyst.MODEL if a.ollama else None
        ):
            parser.error(
                "Different settings for this study. Use its original settings or a new --state directory."
            )
        if a.ollama:
            committee.register(p.ROOT)
    if a.action == "once":
        p.cycle(protocol)
        if a.ollama:
            committee.tick(p.ROOT)
        print(p.STATUS, p.ROOT)
        reports = p.records()
        if not reports:
            return 1
        latest = reports[-1]
        print("Latest saved brief", latest["sealed"])
        for name, result in latest["observations"].items():
            print(name, result["status"], result.get("last") or result.get("error", ""))
        print("Shipping checks", len(latest["physical"]))
        m = latest["market"]
        if m["config"]["symbols"]:
            print(len(m["rows"]), "matched market series,", m["calls"], "requests")
            for error in m["errors"]:
                print(error)
        return 0 if latest["physical"] else 1
    with ThreadingHTTPServer(("127.0.0.1", a.port), p.handler(protocol)) as server:
        if a.action == "watch":
            threading.Thread(target=p.scheduler, args=(protocol,), daemon=True).start()
        print("http://" + p.LOCAL + "/", flush=True)
        print(
            "Collector only. Read the snapshots in SLMar Quant → Shipping.", flush=True
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    sys.exit(main())
