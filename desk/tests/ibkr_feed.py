"""Exercise a fictional TWS socket by default. A real feed requires explicit options."""

import argparse
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit


# Minimal protobuf framing for fictional quote messages, independent of the Rust client.
def number(value):
    out = bytearray()
    while value > 127:
        out.append((value & 127) | 128)
        value >>= 7
    return bytes(out) + bytes([value])


def message(*pairs):
    result = b""
    for tag, v in pairs:
        if isinstance(v, int):
            result += number(tag * 8) + number(v)
        elif isinstance(v, float):
            result += number(tag * 8 + 1) + struct.pack("<d", v)
        else:
            raw = v.encode() if isinstance(v, str) else v
            result += number(tag * 8 + 2) + number(len(raw)) + raw
    return result


def fields(raw):
    it = iter(raw)

    def read():
        value = shift = 0
        while True:
            x = next(it)
            value |= (x & 127) << shift
            if x < 128:
                return value
            shift += 7

    out = {}
    while True:
        key = next(it, None)
        if key is None:
            return out
        assert key < 128, key
        kind = key & 7
        out[key >> 3] = (
            read()
            if kind == 0
            else bytes(next(it) for _ in range(8 if kind == 1 else read()))
        )


def receive(sock, size):
    buf = bytearray()
    while len(buf) < size:
        packet = sock.recv(size - len(buf))
        assert packet, "Unexpected socket close"
        buf.extend(packet)
    return bytes(buf)


def frame(sock):
    (n,) = struct.unpack(">I", receive(sock, 4))
    assert 0 < n < 8000
    return receive(sock, n)


def send(sock, code, payload):
    if code:
        payload = struct.pack(">I", 200 + code) + payload
    sock.sendall(struct.pack(">I", len(payload)) + payload)


def request(sock, *allowed):
    data = frame(sock)
    code = int.from_bytes(data[:4], "big") - 200
    assert code in allowed, ("Unexpected client request", code)
    return code, fields(data[4:])


@contextmanager
def desktop(exe, folder, port, blocked=None):
    env = {"PATH": os.defpath}
    env.update(
        HOME=folder,
        CWF_HOME=folder,
        SLMAR_QUANT_HOME=folder,
        CWF_NO_PUBLIC_QUOTES="1",
        CWF_NO_MODEL="1",
        CWF_IBKR_PORT=str(port),
    )
    if blocked:
        env[blocked] = "1"
    app = subprocess.Popen(
        [exe, "--desktop", "--port", "0", "--no-browser"],
        env=env,
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        app.stdout.readline()
        url = urlsplit(app.stdout.readline().strip())
        if url.hostname != "127.0.0.1" or not url.fragment:
            raise RuntimeError("CWF desktop startup failed.")

        def post(body, code=200, token=True):
            conn = http.client.HTTPConnection(url.hostname, url.port, timeout=4)
            try:
                conn.request(
                    "POST",
                    "/api/terminal",
                    json.dumps(body),
                    {
                        "Origin": "http://" + url.netloc,
                        "X-CWF-Session": url.fragment if token else "bad",
                        "Content-Type": "application/json",
                    },
                )
                result = conn.getresponse()
                if result.status != code:
                    raise RuntimeError(
                        f"Unexpected CWF response {result.status}. Check symbol and socket."
                    )
                raw = result.read()
                assert b"PRIVATE_FIXTURE" not in raw
                return json.loads(raw)
            finally:
                conn.close()

        yield post
    finally:
        app.terminate()
        app.wait(timeout=5)


def report(state, symbol):
    """Redacted evidence only. Keep values, account identifiers and session keys private."""
    row = state.get("quotes", {}).get(symbol, {})
    fields = [k for k in ("bid", "ask", "last") if row.get(k) is not None]
    return {
        "phase": state["phase"],
        "protocol": state.get("server"),
        "error": state.get("error") or row.get("error"),
        "mode": row.get("mode"),
        "fields": fields,
        "confirmed": state["phase"] == "connected"
        and row.get("mode") == "Live"
        and bool(fields),
    }


def live(exe, folder, port, symbol, require_change):
    with desktop(exe, folder, port) as post:
        watch = dict(symbols=[symbol], selected=symbol, trades=False, depth=False)
        try:
            post(dict(action="connect", client=23716, port=port, watch=watch))
            deadline = time.monotonic() + 35
            previous = None
            observed = {}
            while time.monotonic() < deadline:
                state = post(dict(action="status"))
                status = report(state, symbol)
                if require_change:
                    changed = []
                    if status["confirmed"]:
                        for field in status["fields"]:
                            value = state["quotes"][symbol][field]
                            if field in observed and value != observed[field]:
                                changed.append(field)
                            observed[field] = value
                    else:
                        observed.clear()
                    status["changed"] = changed
                if previous != status:
                    print(json.dumps(status), flush=True)
                    previous = status
                if status["confirmed"] and (not require_change or status["changed"]):
                    return True
                if (
                    status["phase"] == "offline"
                    or status["error"]
                    and "10090" not in status["error"]
                ):
                    break
                time.sleep(0.35)
            return False
        finally:
            if post(dict(action="disconnect"))["phase"] != "offline":
                raise RuntimeError("Could not verify disconnect.")
            print("CWF disconnected.")


def run(exe, folder, server, blocked=None):
    with desktop(exe, folder, server.getsockname()[1], blocked) as post:
        status = dict(action="status")
        if blocked:
            post(status, 400)
            return
        post(status, 403, False)
        post(dict(action="orders"), 400)
        assert post(status)["phase"] == "offline"
        watch = dict(
            symbols=["FICT.US", "ART.PA"], selected="FICT.US", trades=True, depth=True
        )
        connect = dict(
            action="connect", client=37, port=server.getsockname()[1], watch=watch
        )
        post(dict(connect, host="example.test"), 400)
        post(dict(connect, port=22), 400)
        assert post(connect)["phase"] == "connecting"

        def until(predicate):
            for _ in range(80):
                view = post(status)
                if predicate(view):
                    return view
                time.sleep(0.025)
            raise AssertionError(("state timeout", view))

        with server.accept()[0] as s:
            s.settimeout(4)
            assert receive(s, 4) == b"API\0"
            assert frame(s).startswith(b"v")
            send(s, 0, b"223\0" b"20261230 09:00:00 UTC\0")
            assert request(s, 71)[1][1] == 37
            send(s, 9, message((1, 100)))
            send(s, 15, message((1, "PRIVATE_FIXTURE")))
            assert request(s, 59)[1][1] == 1
            ids = {}
            for _ in range(4):
                code, q = request(s, 1, 10, 97)
                contract = fields(q[2])
                sym = contract[2]
                assert contract[3] == b"STK" and contract[8] == b"SMART"
                if sym == b"ART":
                    assert contract[9] == b"SBF" and contract[10] == b"EUR"
                else:
                    assert sym == b"FICT" and contract[10] == b"USD"
                if code == 1:
                    assert not q.get(4) and not q.get(5)
                if code == 97:
                    assert not q.get(4), "No tick history"
                if code == 10:
                    assert q[3] == 5 and q[4] == 1
                ids[code, sym] = q[1]
            usd, eur = ids[1, b"FICT"], ids[1, b"ART"]
            for i, kind in [(usd, 1), (eur, 3)]:
                send(s, 58, message((1, i), (2, kind)))
            for i, kind, p in [
                (usd, 1, 10.01),
                (usd, 2, 10.03),
                (usd, 4, 10.02),
                (eur, 68, 17.90),
            ]:
                send(s, 1, message((1, i), (2, kind), (3, p), (4, "100")))
            now = int(time.time())
            trade = message((1, now), (3, 10.02), (4, "60"), (5, "EXCH"))
            send(s, 99, message((1, ids[97, b"FICT"]), (2, 1), (3, trade)))
            row = message(
                (1, 0), (2, 0), (3, 1), (4, 10.01), (5, "50"), (6, "EXCH"), (7, 1)
            )
            depth = ids[10, b"FICT"]
            send(s, 13, message((1, depth), (2, row)))
            state = until(lambda v: v["book"]["bids"] and v["tape"]["bars"])
            evidence = report(state, "FICT.US")
            assert evidence["confirmed"] and "10.02" not in json.dumps(evidence)
            assert not report(state, "ART.PA")["confirmed"]
            assert state["quotes"]["FICT.US"]["last"] == 10.02
            assert state["quotes"]["ART.PA"]["mode"] == "Delayed"
            assert state["quotes"]["ART.PA"]["last"] is None
            assert state["tape"]["trades"][0]["time"] == now
            assert state["book"]["bids"][0]["size"] == 50
            send(s, 4, message((1, depth), (3, 317), (4, "PRIVATE_FIXTURE")))
            until(lambda v: not v["book"]["bids"])
            send(s, 4, message((1, eur), (3, 354), (4, "PRIVATE_FIXTURE")))
            until(lambda v: "354" in (v["quotes"]["ART.PA"]["error"] or ""))
            post(dict(action="watch", watch=dict(watch, trades=False, depth=False)))
            seen = set()
            for _ in range(4):
                code, _ = request(s, 2, 11, 98)
                seen.add(code)
                if seen.issuperset({11, 98}):
                    break
            assert seen.issuperset({11, 98})
            assert not post(status)["tape"]["bars"]
        assert not until(lambda v: v["phase"] == "offline")["quotes"]
        assert post({"action": "disconnect"})["phase"] == "offline"


def verify_diagnostic(exe, server, mode):
    """Run the opt-in diagnostic against another fictional connection."""
    command = [
        sys.executable,
        "-I",
        "-B",
        str(Path(__file__).resolve()),
        str(exe),
        "--live-port",
        str(server.getsockname()[1]),
        "--symbol",
        "EURUSD.FOREX" if mode == "fx" else "FICT.US",
    ]
    if mode == "fx":
        command.append("--require-change")
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, text=True, env={"PATH": os.defpath}
    ) as child:
        with server.accept()[0] as s:
            s.settimeout(4)
            assert receive(s, 4) == b"API\0"
            assert frame(s).startswith(b"v")
            send(s, 0, b"223\0" b"20261230 09:00:00 UTC\0")
            assert request(s, 71)[1][1] == 23716
            send(s, 9, message((1, 100)))
            send(s, 15, message((1, "PRIVATE_FIXTURE")))
            assert request(s, 59)[1][1] == 1
            _, q = request(s, 1)
            assert not q.get(4) and not q.get(5)
            contract = fields(q[2])
            if mode == "fx":
                assert contract[2] == b"EUR" and contract[10] == b"USD"
                assert contract[3] == b"CASH" and contract[8] == b"IDEALPRO"
            else:
                assert contract[2] == b"FICT"
            if mode in ("live", "fx"):
                send(s, 58, message((1, q[1]), (2, 1)))
                send(s, 1, message((1, q[1]), (2, 1), (3, 10.02), (4, "100")))
                if mode == "fx":
                    time.sleep(0.75)
                    send(s, 1, message((1, q[1]), (2, 1), (3, 10.03), (4, "100")))
            else:
                send(s, 4, message((1, q[1]), (3, 10089), (4, "PRIVATE_FIXTURE")))
            output, _ = child.communicate(timeout=6)
            assert child.returncode == (1 if mode == "denied" else 0)
            assert all(v not in output for v in ("PRIVATE_FIXTURE", "10.02", "10.03"))
            assert "CWF disconnected." in output
            assert ('"confirmed": true' in output) == (mode != "denied")
            if mode == "fx":
                assert '"changed": ["bid"]' in output
            if mode == "denied":
                assert "10089" in output and "API subscription" in output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument(
        "--live-port",
        type=int,
        help="Explicitly request one streaming quote from local TWS",
    )
    parser.add_argument("--symbol", help="Single .US, .PA or .FOREX symbol to check")
    parser.add_argument(
        "--require-change",
        action="store_true",
        help="Require a second live value for the same price field",
    )
    args = parser.parse_args()
    exe = args.binary.resolve(strict=True)
    if args.live_port is not None or args.symbol or args.require_change:
        if (
            not args.symbol
            or args.live_port is None
            or not 1024 <= args.live_port <= 65535
        ):
            parser.error("Supply both --symbol and --live-port (1024 to 65535).")
        if (
            os.environ.get("CWF_NO_QUOTES") is not None
            or os.environ.get("CWF_EXAMPLE") is not None
        ):
            parser.error(
                "Live verification disabled in offline and example environments."
            )
        with tempfile.TemporaryDirectory() as home:
            try:
                ok = live(exe, home, args.live_port, args.symbol, args.require_change)
            except (OSError, RuntimeError, http.client.HTTPException) as exc:
                parser.error(str(exc))
        raise SystemExit(0 if ok else 1)
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(4)
        for flag in (None, "CWF_NO_QUOTES", "CWF_EXAMPLE"):
            with tempfile.TemporaryDirectory() as home:
                run(exe, home, server, flag)
        for mode in ("live", "denied", "fx"):
            verify_diagnostic(exe, server, mode)
    print(
        "PASS loopback TWS handshake, request allowlist, no snapshots, live and delayed data, FX price changes, tape, SMART book, reset, permissions, cancel, socket loss, offline guards"
    )
