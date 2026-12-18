"""One trusted HTTP receiver double for local QA. No sender, keys or wire payments.

The checksummed payload is deliberately not a signed Fiber invoice. Responses are
invented RPC shapes. No HTTP route can set the test state; only the in-process
test driver can do so. This module is not imported by the running application.
"""
from contextlib import contextmanager
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import threading
import time

from fiber import PRICE, PUDGE


KEY = "03" + "c" * 64


def form_text(seed="invalid-fixture"):
    """Make a checksum-valid but intentionally non-redeemable test string."""
    hrp, data = "fibt100000000", [1] + [0]*120 + [v & 31 for v in hashlib.shake_256(seed.encode()).digest(320)]
    chk=1
    abc="qpzry9x8gf2tvdw0s3jn54khce6mua7l"
    for v in [ord(x)>>5 for x in hrp]+[0]+[ord(x)&31 for x in hrp]+data+[0]*6:
        top=chk>>25;chk=((chk&0x1ffffff)<<5)^v
        for i,tap in enumerate((0x3b6a57b2,0x26508e6d,0x1ea119fa,0x3d4233dd,0x2a1462b3)):
            if top&(1<<i):
                chk^=tap
    chk^=0x2bc830a3
    return hrp+"1"+"".join(abc[k] for k in data+[(chk>>(5*q))&31 for q in range(5,-1,-1)])


def example(ident, issued_ms, target=KEY):
    digest = hashlib.sha256(("nonpayable:" + ident).encode()).hexdigest()
    return {"invoice_address": form_text(digest), "invoice": {
        "currency": "Fibt", "amount": hex(PRICE), "signature": "a" * 208,
        "data": {"timestamp": hex(issued_ms), "payment_hash": "0x" + digest,
                 "attrs": [{"payee_public_key": target}, {"description": ident},
                           {"expiry_time": "0xb4"}]}}}


class ReceiverDouble:
    def __init__(self, clock=time.time):
        self.clock, self.pubkey, self.chain = clock, KEY, PUDGE
        self.lock = threading.RLock()
        self.records, self.status, self.calls = {}, {}, []
        self.offline = False
        self.on_read = lambda result: result
        self.initial = "Open"

    def set_status(self, value, digest=None):
        with self.lock:
            if digest is None:
                digest = next(reversed(self.records))
            self.status[digest] = value

    def result(self, method, payload):
        with self.lock:
            self.calls.append(method)
            if self.offline:
                raise OSError("fixture offline")
            if method == "node_info":
                assert payload is None
                return {"chain_hash": self.chain, "pubkey": self.pubkey}
            if method == "new_invoice":
                assert set(payload) == {"amount","currency","expiry","description","allow_mpp"}
                assert payload["amount"] == hex(PRICE) and payload["currency"] == "Fibt"
                assert payload["allow_mpp"] is False and payload["expiry"] == "0xb4"
                item = example(payload["description"], int(self.clock() * 1000), self.pubkey)
                digest = item["invoice"]["data"]["payment_hash"]
                self.records[digest] = item
                self.status[digest] = self.initial
                return deepcopy(item)
            if method == "parse_invoice":
                assert set(payload) == {"invoice"}
                matches = [r["invoice"] for r in self.records.values()
                           if r["invoice_address"] == payload["invoice"]]
                assert len(matches) == 1
                return {"invoice": deepcopy(matches[0])}
            if method == "get_invoice":
                assert set(payload) == {"payment_hash"}
                digest = payload["payment_hash"]
                item = deepcopy(self.records[digest])
                return self.on_read(dict(item, status=self.status[digest]))
            raise AssertionError("unexpected RPC method")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        status = 200
        try:
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path != "/" or req["jsonrpc"] != "2.0":
                raise ValueError
            result = self.server.fixture.result(req["method"], req.get("params", [None])[0])
            content = json.dumps({"jsonrpc": "2.0", "id": req["id"], "result": result}).encode()
        except (OSError, KeyError, ValueError, AssertionError, IndexError):
            status, content = 503, b"{}"
        self.send_response(status)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(content)


@contextmanager
def run_receiver(clock=time.time):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.fixture = ReceiverDouble(clock)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval":.02}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(2)
