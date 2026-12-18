"""Receiver-only acceptance test: real app subprocess + isolated unsigned FNN fixture.

Does not contact an existing node, create a real invoice, or send a payment.
Run from the repository: python qa/invoice_check.py [--chromium /path/to/chromium]
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

from PIL import Image
from playwright.sync_api import expect, sync_playwright
import zxingcpp

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from tests.receiver_fixture import run_receiver

results = []


def check(condition, label):
    if not condition:
        raise AssertionError(label)
    results.append(label)
    print("PASS:", label, flush=True)


@contextmanager
def entrypoint(node):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory() as tmp:
        # No --mode and no sender: the actual default must be merchant.
        command = [sys.executable, "-B", str(BASE / "app.py"), "--receiver-port", str(node.server_port),
                   "--port", str(port), "--db", str(Path(tmp) / "fixture.sqlite")]
        app = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
        try:
            if "[merchant]" not in app.stdout.readline():
                raise RuntimeError("merchant did not start")
            yield f"http://127.0.0.1:{port}/"
        finally:
            app.terminate()
            try:
                app.wait(timeout=5)
            except subprocess.TimeoutExpired:
                app.kill()
                app.wait()


def decode(blob):
    with Image.open(BytesIO(blob)) as image:
        match = zxingcpp.read_barcode(image.convert("L"))
        return match.bytes if match else b""


def verify(browser, width, height):
    issues, outbound = [], []
    name = str(width) + ": "
    with run_receiver() as node, entrypoint(node) as url:
        f = node.fixture
        ctx = browser.new_context(viewport={"width": width, "height": height}, locale="en-US",
                                  is_mobile=width < 500, has_touch=width < 500, device_scale_factor=1)
        stranger = browser.new_context()
        try:
            def network(route):
                if route.request.url.startswith(url):
                    route.continue_()
                else:
                    outbound.append("unexpected URL")
                    route.abort()
            ctx.route("**/*", network)
            ctx.grant_permissions(["clipboard-write", "clipboard-read"], origin=url.rstrip("/"))
            page = ctx.new_page()
            page.on("pageerror", lambda _: issues.append("page exception"))
            page.goto(url)
            expect(page.locator(".slot.free").first).to_be_enabled()
            page.locator("#language").click()
            check("Merchant" in page.locator("#mode").inner_text(), name+"actual CLI defaults to merchant")
            page.locator(".slot.free").nth(1).click()
            page.locator("#reserve").click()
            expect(page.locator("#invoicePane")).to_be_visible()
            expect(page.locator("#invoiceQr")).to_have_js_property("complete", True)
            expect(page.locator("#invoiceQr")).to_be_visible()
            state = ctx.request.get(url + "api/state").json()["current"]
            raw = state["invoice"]
            ref = state["id"]
            check(raw == page.locator("#invoice").input_value(), name+"same reservation and raw text")
            check(not page.locator("#pay").is_visible() and not page.locator("#lab").is_visible()
                  and not page.locator("#proof").is_visible(), name+"no payer control, mock action or old receipt")
            check(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name+"fits screen")
            image = page.locator("#invoiceQr")
            source = ctx.request.get(url.rstrip("/") + image.get_attribute("src"))
            check(source.status == 200 and decode(source.body()) == raw.encode("ascii"),
                  name+"ZXing decodes local PNG byte-for-byte")
            check(decode(image.screenshot()) == raw.encode("ascii"), name+"ZXing decodes rendered QR")
            page.locator("#copy").click()
            expect(page.locator("#copy")).to_have_text("Copied")
            check(page.evaluate("navigator.clipboard.readText()") == raw, name+"clipboard exact raw invoice")
            for path in ("api/state?ref=", "api/invoice-qr?ref="):
                check(stranger.request.get(url+path+ref).status == 404, name+"private "+path.split("?")[0])
            check(stranger.request.post(url+"api/check", data={"ref":ref},
                  headers={"X-LayerPass":"local-v2"}).status == 404, name+"second browser cannot poll it")
            forged = ctx.request.post(url+"api/check", data={"ref":ref,"status":"Paid"},
                                      headers={"X-LayerPass":"local-v2"})
            check(forged.status == 400 and not page.locator("#code").is_visible(),
                  name+"client cannot attest payment")
            f.set_status("Received")
            page.locator("#check").click()
            expect(page.locator("#stateLine")).to_have_text("Receiving")
            check(not page.locator("#invoicePane").is_visible() and not page.locator("#code").is_visible(),
                  name+"Received hides QR, does not issue a pass")
            check(ctx.request.get(url+"api/invoice-qr?ref="+ref).status == 404, name+"QR route closed")
            f.set_status("Paid")
            page.locator("#check").click()
            expect(page.locator("#code")).to_be_visible()
            token = page.locator("#code").inner_text()
            check(bool(token) and "Paid" in page.locator("#hash").inner_text(),
                  name+"merchant Paid only, no routing fee claimed")
            page.reload()
            expect(page.locator("#code")).to_be_visible()
            page.locator("#check").click()
            check(page.locator("#code").inner_text() == token, name+"refresh and recheck preserve one code")
            check(stranger.request.get(url+"api/state?ref="+ref).status == 404,
                  name+"second browser cannot retrieve the code")
            check(set(f.calls) == {"node_info","new_invoice","parse_invoice","get_invoice"}
                  and f.calls.count("new_invoice") == 1, name+"one invoice; receiver-only RPC")
            check(not issues and not outbound, name+"no external browser requests or script errors")
        finally:
            stranger.close()
            ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium", type=Path)
    args = parser.parse_args()
    options = {"headless":True}
    if args.chromium:
        options["executable_path"] = str(args.chromium.resolve(strict=True))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**options)
        try:
            print("Chromium", browser.version)
            for size in [(1280, 860), (390, 844), (320, 720)]:
                verify(browser, *size)
        finally:
            browser.close()
    print(f"{len(results)} merchant checks passed. Synthetic RPC only; no testnet payment.")
