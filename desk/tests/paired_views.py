"""Verify the paired-phone UI and deletion across browsers using a temporary profile."""

import http.client
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[2]
fixture = runpy.run_path(str(root / "examples/try_cwf.py"))["fixture"]
host = "desk.example.ts.net:8450"
origin = "https://" + host
pair = {
    "Host": host,
    "Tailscale-User-Login": "fixture",
    "X-Forwarded-For": "100.80.0.4",
}


def exercise(exe, folder, photos):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("SLMAR_QUANT_", "EODHD_", "CWF_", "OPENROUTER_"))
    }
    fixture(folder, exe, env)
    env["CWF_NO_QUOTES"] = "1"
    env.update(
        CWF_PHONE_HOST=host,
        CWF_PHONE_USER="fixture",
        CWF_PHONE_IPS="100.80.0.4",
    )
    with socket.socket() as test:
        test.bind(("127.0.0.1", 0))
        port = test.getsockname()[1]
    desktop = subprocess.Popen(
        [exe, "--no-browser", "--port", "0"], env=env, stdout=subprocess.PIPE, text=True
    )
    paired = subprocess.Popen([exe, "--paired-phone", "--port", str(port)], env=env)

    def exchange(method, path, headers, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=25)
        try:
            conn.request(method, path, body=body, headers=headers)
            r = conn.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            conn.close()

    try:
        desktop.stdout.readline()
        address = desktop.stdout.readline().strip()
        for _ in range(150):
            try:
                assert exchange("GET", "/", {"Host": host})[0] == 403
                break
            except ConnectionRefusedError:
                time.sleep(0.1)
        else:
            raise RuntimeError("paired fixture unavailable")
        assert exchange("GET", "/", {**pair, "X-Forwarded-For": "100.80.0.9"})[0] == 403
        assert exchange("GET", "/", {**pair, "Tailscale-User-Login": "other"})[0] == 403
        assert (
            exchange(
                "POST",
                "/api/views",
                {**pair, "Origin": origin, "Content-Type": "application/json"},
                "{}",
            )[0]
            == 403
        )
        assert (
            exchange(
                "POST",
                "/api/init",
                {
                    **pair,
                    "Origin": "https://other.invalid",
                    "Content-Type": "application/json",
                },
                "{}",
            )[0]
            == 403
        )
        headers = {**pair, "Origin": origin, "Content-Type": "application/json"}
        state = json.loads(exchange("POST", "/api/init", headers, "{}")[2])
        assert not state["providers"]["canConfigure"] and not state["providers"]["coders"] and not state["desktop"]
        headers["X-CWF-Session"] = state["pairedSession"]
        for api in ("credentials", "view_coder","market_plan","market_read","model_status"):
            code, _, data = exchange("POST", "/api/" + api, headers, "{}")
            assert code == 400
            assert "desktop" in str(data) or "disabled" in str(data)
        manifest = json.loads(exchange("GET", "/manifest.webmanifest", pair)[2])
        assert manifest["start_url"] == manifest["scope"] == manifest["id"] == "/"
        assert manifest["short_name"] == "CWF"
        for url in ("/icon-180.png", *[v["src"] for v in manifest["icons"]]):
            status, headers, data = exchange("GET", url, pair)
            assert status == 200 and data
            if url.endswith(".png"):
                data_size = int(url[6:9])
                assert (
                    int.from_bytes(data[16:20], "big")
                    == int.from_bytes(data[20:24], "big")
                    == data_size
                )
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            errors = []

            def new_page(mobile):
                page = browser.new_page(
                    viewport=(
                        {"width": 390, "height": 844}
                        if mobile
                        else {"width": 1280, "height": 720}
                    ),
                    is_mobile=mobile,
                    has_touch=mobile,
                )
                page.set_default_timeout(12000)
                page.on("pageerror", lambda e: errors.append(type(e).__name__))
                page.on(
                    "console",
                    lambda msg: (
                        errors.append("console error") if msg.type == "error" else None
                    ),
                )

                def bridge(route):
                    r = route.request
                    if not mobile:
                        if r.url.startswith(address.split("#")[0]):
                            return route.continue_()
                        return route.abort()
                    u = urlsplit(r.url)
                    if u.netloc != host or u.scheme != "https" or u.path == "/api/data":
                        errors.append("Unexpected request")
                        return route.abort()
                    headers = {
                        k: v
                        for k, v in r.headers.items()
                        if k
                        in ["content-type", "origin", "x-cwf-session", "sec-fetch-site"]
                    }
                    status, response, data = exchange(
                        r.method, u.path, {**headers, **pair}, r.post_data_buffer
                    )
                    route.fulfill(status=status, headers=response, body=data)

                page.route("**/*", bridge)
                page.goto(origin if mobile else address)
                page.locator("#compose").wait_for()
                return page

            pc = new_page(False)
            pc.locator("[data-act=idea]").nth(0).click()
            pc.locator(".stock-row").nth(4).wait_for()
            pc.locator("[data-nav=home]").click()
            pc.locator("[data-act=idea]").nth(1).click()
            pc.locator(".fx-item").first.wait_for()

            def remove(page, name, yes):
                btn = page.locator("#viewList").get_by_role(
                    "button", name="Delete View “" + name + "”", exact=True
                )

                def response(dialog):
                    assert name in dialog.message
                    dialog.accept() if yes else dialog.dismiss()

                page.once("dialog", response)
                btn.click()
                if yes:
                    btn.wait_for(state="detached")

            def check_icons(page, mobile):
                entries = page.locator("#viewList .view-entry")
                assert (
                    entries.count()
                    == page.locator("#viewList .view-delete").count()
                    == 2
                )
                assert entries.evaluate_all(
                    "a=>a.every(n=>n.scrollWidth<=n.clientWidth+1)"
                )
                for btn in page.locator("#viewList .view-delete").all():
                    size = btn.bounding_box()
                    assert min(size["width"], size["height"]) >= (44 if mobile else 32)
                    assert "trash.svg" in btn.evaluate(
                        "e=>getComputedStyle(e,'::before').maskImage"
                    )

            check_icons(pc, False)
            phone = new_page(True)
            phone.locator("#railShow").click()
            phone.locator("#viewList .view-open").first.click()
            phone.locator(".stock-row").nth(4).wait_for()
            phone.locator("#railShow").click()
            phone.wait_for_timeout(300)
            check_icons(phone, True)
            if photos:
                pc.screenshot(path=str(photos / "sidebar-desktop.png"))
                phone.screenshot(path=str(photos / "sidebar-phone.png"))
            remove(phone, "FX & macro", False)
            check_icons(phone, True)
            remove(phone, "FX & macro", True)
            assert phone.locator(".stock-row").count() == 5
            assert phone.locator(".view-name").inner_text() == "Swing Hunter"
            remove(phone, "Swing Hunter", True)
            phone.locator(".chat-welcome").wait_for()
            pc.reload()
            pc.locator("#compose").wait_for()
            assert pc.locator("#viewList .view-delete").count() == 0
            pc.locator("[data-act=idea]").nth(0).click()
            pc.locator(".stock-row").nth(4).wait_for()
            pc.locator("[data-act=viewMenu]").click()
            pc.locator("[data-act=cloneView]").click()
            pc.locator("#viewList .view-entry").nth(1).wait_for()
            pc.locator(".view-name").click()
            pc.locator("#viewTitle").fill("Swing Hunter")
            pc.locator("[data-act=nameView]").click()
            badges = pc.locator("#viewList .copy-id")
            badges.nth(1).wait_for()
            check_icons(pc, False)
            tags = badges.all_inner_texts()
            assert len(set(tags)) == 2
            active_tag = pc.locator("#viewList .current .copy-id").inner_text()
            assert pc.locator(".view-name").inner_text() == "Swing Hunter " + active_tag
            phone.reload()
            phone.locator("#compose").wait_for()
            phone.locator("#railShow").click()
            phone.locator("#viewList .copy-id").nth(1).wait_for()
            phone.wait_for_timeout(300)
            check_icons(phone, True)
            assert phone.locator("#viewList .copy-id").all_inner_texts() == tags
            for page in [pc, phone]:
                assert page.locator("#viewList .view-open span").evaluate_all(
                    "a=>a.every(n=>n.scrollWidth<=n.clientWidth+1)"
                )
            if photos:
                pc.screenshot(path=str(photos / "duplicates.png"))
                phone.screenshot(path=str(photos / "duplicates-phone.png"))
            remove(pc, "Swing Hunter " + next(t for t in tags if t != active_tag), True)
            assert badges.count() == 0
            assert pc.locator(".view-name").inner_text() == "Swing Hunter"
            assert (
                pc.locator(".view-head .view-delete").get_attribute("aria-label")
                == "Delete View “Swing Hunter”"
            )
            remove(pc, "Swing Hunter", True)
            pc.locator(".chat-welcome").wait_for()
            assert not errors, errors[:2]
            browser.close()
            print(
                "PASS paired fixture, origin, session, icons, cancellation, inactive and active deletion, duplicate labels, last View, shared persistence"
            )
    finally:
        for p in (paired, desktop):
            p.terminate()
            p.wait(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        exercise(
            (
                sys.argv[1]
                if len(sys.argv) > 1
                else root / "target/release/chat-with-fundamentals"
            ),
            Path(temp),
            Path(sys.argv[2]) if len(sys.argv) > 2 else None,
        )
