"""LayerPass: run with python3 app.py. Binds only the local loopback interface."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import http.cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import threading
from urllib.parse import parse_qs, urlsplit

from qr import encode_png
from fiber import Merchant, Inconsistent, Unavailable
from ledger import Ledger, Problem, REF, HOLD, SLOT

ROOT = Path(__file__).resolve().parent
FILES = {
    "/": ("static/index.html", "text/html; charset=utf-8"),
    "/app.js": ("static/app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("static/style.css", "text/css; charset=utf-8"),
    "/printer.svg": ("static/printer.svg", "image/svg+xml"),
    "/field-check.json": ("evidence/field-check.json", "application/json; charset=utf-8"),
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; object-src 'none'")


def validate_ref(value):
    if not isinstance(value, str) or not REF.fullmatch(value):
        raise Problem("bad_input", 400)
    return value


class LocalApp(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, ledger, port):
        self.ledger = ledger
        self.terminal_reads = {}
        super().__init__(("127.0.0.1", port), Handler)
        self.cookie_name = "lp_" + ledger.mode + "_" + str(self.server_port)
        self.allowed_hosts = {f"{host}:{self.server_port}" for host in ("127.0.0.1", "localhost")}

    def reconcile_once(self, stop=None):
        """Keep watching an open invoice if its browser was closed before settlement."""
        db = self.ledger
        with db.connection() as con:
            now = db.now()
            rows = con.execute(
                """SELECT owner,id FROM reservation WHERE active=1 AND
                   ((state IN ('OPEN','RECEIVED','CHECK') AND (? OR deadline<=?))
                     OR (state='ISSUING' AND created<=?))
                   ORDER BY deadline LIMIT 12""",
                (db.mode == "merchant", now, now - 45),
            ).fetchall()
            if db.mode == "merchant":
                # A terminal record can never issue a pass. Briefly re-read
                # closed holds so a contradictory late Paid reaches the desk,
                # including when the original browser is gone.
                terminal = con.execute(
                    """SELECT owner,id FROM reservation WHERE state IN ('EXPIRED','CANCELLED')
                       AND slot+?>? ORDER BY updated DESC""", (SLOT, now)).fetchall()
                due = {r["id"]:self.terminal_reads.get(r["id"], 0) for r in terminal}
                self.terminal_reads = due
                for r in sorted(terminal, key=lambda r: due[r["id"]])[:2]:
                    if now >= due[r["id"]]:
                        due[r["id"]] = now + 30
                        rows.append(r)
        for row in rows:
            if stop is not None and stop.is_set():
                break
            try:
                db.check(row["owner"], row["id"])
            except (sqlite3.Error, Problem):
                # A different hold must not be starved by one contested row.
                continue

    def sweep(self, stop):
        # A tab may disappear before settlement. Read status while it is still timely.
        # This can never issue an invoice, send money, or modify printer hardware.
        while not stop.is_set():
            try:
                self.reconcile_once(stop)
            except sqlite3.Error:
                pass
            if stop.wait(4):
                break

    def handle_error(self, request, client_address):
        # Do not leak URLs, payloads or RPC errors.
        print("A local connection ended before completion.", file=sys.stderr)


class Handler(BaseHTTPRequestHandler):
    server_version = "LayerPass/2"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, *args):
        pass

    def _reply(self, status, body, mime="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        for header, value in (
            ("Content-Type", mime), ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", CSP),
            ("X-Frame-Options", "DENY"), ("Cross-Origin-Resource-Policy", "same-origin"),
            ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
        ):
            self.send_header(header, value)
        if getattr(self, "new_cookie", None):
            self.send_header("Set-Cookie", self.new_cookie)
        self.end_headers()
        self.wfile.write(body)

    def _session(self, post):
        cookies = http.cookies.SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except http.cookies.CookieError:
            pass
        name = self.server.cookie_name
        raw = cookies[name].value if name in cookies else ""
        if not re.fullmatch("[0-9a-f]{64}", raw):
            if post:
                raise Problem("missing_session", 403)
            raw = secrets.token_hex(32)
            self.new_cookie = f"{name}={raw}; HttpOnly; Path=/; SameSite=Strict; Max-Age=86400"
        return hashlib.sha256(bytes.fromhex(raw)).hexdigest()

    def _payload(self):
        if (self.headers.get("X-LayerPass") != "local-v2"
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding") is not None):
            raise Problem("bad_request", 400)
        size = self.headers.get("Content-Length", "")
        if not size.isdecimal() or len(size) > 5 or not 2 <= int(size) <= 2048:
            raise Problem("bad_request", 400)
        def unique(pairs):
            if len({k for k, _ in pairs}) != len(pairs):
                raise Problem("bad_input", 400)
            return dict(pairs)
        data = json.loads(self.rfile.read(int(size)), object_pairs_hook=unique)
        if type(data) is not dict:
            raise Problem("bad_input", 400)
        return data

    def _route(self, post):
        host = self.headers.get("Host")
        if host not in self.server.allowed_hosts:
            raise Problem("wrong_host", 403)
        if self.headers.get("Origin") not in (None, "http://" + host):
            raise Problem("wrong_origin", 403)
        if self.headers.get("Sec-Fetch-Site") not in (None, "none", "same-origin"):
            raise Problem("wrong_origin", 403)
        url = urlsplit(self.path)
        if url.scheme or url.netloc or url.fragment:
            raise Problem("bad_input", 400)
        if not post and url.path in FILES:
            name, mime = FILES[url.path]
            return self._reply(200, (ROOT / name).read_bytes(), mime)
        db = self.server.ledger
        if not post:
            if url.path not in ("/api/state", "/api/invoice-qr"):
                raise Problem("not_found", 404)
            params = parse_qs(url.query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
            if set(params) - {"ref"}:
                raise Problem("bad_input", 400)
            ref = validate_ref(params["ref"][0]) if "ref" in params else None
            owner = self._session(False)
            if url.path == "/api/invoice-qr":
                if ref is None:
                    raise Problem("bad_input", 400)
                encoded = db.open_invoice(owner, ref)
                png = encode_png(encoded)
                # Rendering takes time. Recheck state before returning any pixels.
                if encoded != db.open_invoice(owner, ref):
                    raise Problem("not_found", 404)
                return self._reply(200, png, "image/png")
            return self._reply(200, db.dashboard(owner, ref))
        if url.query:
            raise Problem("bad_input", 400)
        owner = self._session(True)
        data = self._payload()
        if url.path == "/api/reserve":
            if set(data) != {"slot", "nonce"}:
                raise Problem("bad_input", 400)
            ref = db.reserve(owner, data["slot"], data["nonce"])
        elif url.path == "/api/check":
            if set(data) != {"ref"}:
                raise Problem("bad_input", 400)
            ref = validate_ref(data["ref"])
            db.check(owner, ref)
        elif url.path == "/api/demo" and db.mode == "sandbox":
            if set(data) != {"ref", "action"} or not isinstance(data["action"], str):
                raise Problem("bad_input", 400)
            ref = validate_ref(data["ref"])
            db.simulate(owner, ref, data["action"])
        else:
            raise Problem("not_found", 404)
        return self._reply(200, db.dashboard(owner, ref))

    def _dispatch(self, post):
        try:
            self._route(post)
        except Problem as exc:
            self._reply(exc.status, {"error":exc.code})
        except (ValueError, RecursionError, UnicodeError):
            self._reply(400, {"error":"bad_input"})
        except (sqlite3.Error, OSError, Unavailable, Inconsistent):
            self._reply(503, {"error":"unavailable"})

    def do_GET(self):
        self._dispatch(False)

    def do_POST(self):
        self._dispatch(True)


def print_board(db):
    """Counter-only view. No pass, invoice, cookie, owner, amount or payment hash."""
    tz = timezone(timedelta(hours=9))
    print(f"P1 / {db.mode} / JST  |  local snapshot, not a settlement check")
    with db.connection() as con:
        rows = con.execute(
            """SELECT slot,state,id,active FROM reservation
               WHERE (slot>? AND active=1) OR state='REVIEW'
               ORDER BY slot DESC,created DESC LIMIT 32""",
            (db.now() - SLOT,),
        ).fetchall()
    if not rows:
        print("No current reservations or unresolved reviews.")
    for row in reversed(rows):
        start = datetime.fromtimestamp(row["slot"], tz)
        end = start + timedelta(seconds=SLOT)
        marker = " [old claim]" if not row["active"] else ""
        print(f"{start:%Y-%m-%d %H:%M}..{end:%H:%M}  {row['state']:>10}  ref ...{row['id'][-8:]}{marker}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="LayerPass | private 3D-printer reservation test bench")
    parser.add_argument("--port", type=int, default=8741)
    parser.add_argument("--mode", choices=["merchant", "fiber", "sandbox"], default="merchant",
                        help="merchant = the local Pudge receiver (fiber is an alias); sandbox is offline")
    parser.add_argument("--merchant-pubkey", help="optional pinned public key of the receiving FNN")
    parser.add_argument("--receiver-port", type=int, default=8237)
    parser.add_argument("--db", help="separate SQLite file for this mode; defaults to .local/")
    parser.add_argument("--hold-sec", type=int, default=HOLD, help="15–300 s in sandbox; fixed at 180 s on testnet")
    desk = parser.add_mutually_exclusive_group()
    desk.add_argument("--board", action="store_true", help="local operator schedule; no pass codes or RPC requests")
    desk.add_argument("--redeem", action="store_true", help="operator only; read a pass at the counter, not via HTTP")
    opts = parser.parse_args(argv)
    os.umask(0o077)
    if not 1024 <= opts.port <= 65535:
        parser.error("invalid app port")
    if opts.mode == "fiber":
        opts.mode = "merchant"
    if opts.mode == "merchant" and opts.port == opts.receiver_port:
        parser.error("app and node ports must differ")
    if opts.mode == "sandbox" and opts.merchant_pubkey:
        parser.error("sandbox has no receiver")
    try:
        provider = Merchant(opts.receiver_port, opts.merchant_pubkey) if opts.mode == "merchant" else None
        peer = provider.identify() if provider and not (opts.redeem or opts.board) else None
        db = Ledger(opts.db or ROOT / ".local" / (opts.mode + "-v2.sqlite3"), provider, hold=opts.hold_sec)
        if peer is not None:
            db.pin_merchant(peer)
    except (Unavailable, Inconsistent):
        print("STOP: verify the trusted Pudge receiver, its public key and --receiver-port. No fallback.", file=sys.stderr)
        return 2
    except ValueError as exc:
        parser.error(str(exc))
    if opts.board:
        print_board(db)
        return 0
    if opts.redeem:
        try:
            slot = db.redeem(input("Single-use pass: ").strip().upper().replace("-", ""))
            start = datetime.fromtimestamp(slot, timezone(timedelta(hours=9)))
            print(f"ADMITTED in {db.mode} ledger only; P1 at {start:%Y-%m-%d %H:%M} JST. No machine command sent.")
            return 0
        except (Problem, EOFError) as exc:
            print("NOT ADMITTED:", getattr(exc, "code", "missing_pass"))
            return 1
    stop = threading.Event()
    with LocalApp(db, opts.port) as app:
        threading.Thread(target=app.sweep, args=(stop,), daemon=True).start()
        print(f"LayerPass [{opts.mode}] http://127.0.0.1:{app.server_port}/  |  no automatic payments", flush=True)
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
