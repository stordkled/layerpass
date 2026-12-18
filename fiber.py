"""LayerPass v2: a private, merchant-only Pudge Fiber adapter.

The operator trusts its own configured loopback FNN, not a browser or payer.
Payment decisions never require the customer's node, secrets, or routing data.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import http.client
import json
import re
import secrets

PRICE = 100_000_000  # one CKB in shannons, never a floating point number
PUDGE = "0x10639e0895502b5688a6be8cf69460d76541bfa4821629d86d62ba0aae3f9606"
HASH = re.compile(r"0x[0-9a-f]{64}")
NODE = re.compile(r"(?:02|03)[0-9a-f]{64}")
HEX = re.compile(r"0x(?:0|[1-9a-f][0-9a-f]{0,31})")
ALLOWED = frozenset(("node_info", "new_invoice", "parse_invoice", "get_invoice"))
LIMIT = 256 * 1024


class Unavailable(Exception):
    """No reliable evidence: do not infer that it is safe to release the slot."""


class Inconsistent(Exception):
    """The response was structurally invalid or contradicted a locked value."""


def check(ok, reason):
    if not ok:
        raise Inconsistent(reason)


def uint(value):
    check(isinstance(value, str) and HEX.fullmatch(value), "bad_integer")
    return int(value, 16)


def node_key(value):
    check(isinstance(value, str), "bad_peer")
    key = value.removeprefix("0x")
    check(NODE.fullmatch(key), "bad_peer")
    return key


def fibt_checksum(text):
    """Only a transport checksum + amount check, NOT a signature or proof of payment."""
    if not isinstance(text, str) or not 30 <= len(text) <= 8192 or text.lower() != text:
        return False
    hrp, sep, data = text.rpartition("1")
    if not sep or hrp != "fibt" + str(PRICE):
        return False
    alphabet = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
    if not data or data[0] != "p" or any(c not in alphabet for c in data):
        return False
    values = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    chk = 1
    for v in values + [alphabet.index(c) for c in data]:
        top = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ v
        for bit, generator in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            if (top >> bit) & 1:
                chk ^= generator
    return chk == 0x2BC830A3


@dataclass(frozen=True)
class Bill:
    encoded: str
    payment_hash: str
    amount: int
    currency: str
    issued_ms: int
    ttl: int
    label: str
    receiver: str
    fingerprint: str

    @property
    def expires(self):
        return self.issued_ms // 1000 + self.ttl


@dataclass(frozen=True)
class Observation:
    bill: Bill
    invoice_status: str


def unique_object(items):
    if len(items) != len({k for k, _ in items}):
        raise ValueError("duplicate RPC member")
    return dict(items)


def invalid_constant(_):
    raise ValueError("non-finite JSON number")


def label_for(reference, slot):
    # Stable, unique, short, and free of user names and print-file contents.
    return f"LayerPass / P1 / {slot} UTCs / {reference}"


class LocalNode:
    """HTTP on literal loopback only. No redirects, proxies, cookies or raw RPC logs."""

    def __init__(self, port):
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError("use an unprivileged local TCP port")
        self.port = port

    def call(self, method, params=None):
        if method not in ALLOWED:
            raise ValueError("not a LayerPass RPC")
        ident = secrets.token_hex(8)
        msg = {"id": ident, "jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = [params]
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2.5)
        try:
            conn.request("POST", "/", json.dumps(msg), {"Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise Unavailable("node_http")
            raw = response.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise Unavailable("node_oversize")
            payload = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
        except (OSError, http.client.HTTPException, ValueError, RecursionError) as e:
            raise Unavailable("node_unavailable") from e
        finally:
            conn.close()
        if not isinstance(payload, dict) or payload.get("id") != ident or payload.get("jsonrpc") != "2.0":
            raise Unavailable("node_bad_envelope")
        if "error" in payload or not isinstance(payload.get("result"), dict):
            raise Unavailable("node_rpc")
        return payload["result"]


class Merchant:
    """One operator-controlled receiver. Its identity is pinned for the process."""

    def __init__(self, receiver_port=8237, expected_key=None):
        self.receiver = LocalNode(receiver_port)
        self.expected = None if expected_key is None else node_key(expected_key)

    def identify(self):
        info = self.receiver.call("node_info")
        check(info.get("chain_hash") == PUDGE, "not_pudge")
        peer = node_key(info.get("pubkey"))
        check(self.expected is None or peer == self.expected, "merchant_changed")
        self.expected = peer
        return peer

    @staticmethod
    def decode(meta, text, peer, label):
        check(isinstance(meta, dict), "no_metadata")
        check(meta.get("currency") == "Fibt", "wrong_network")
        check(uint(meta.get("amount")) == PRICE, "wrong_amount")
        check(fibt_checksum(text), "invalid_invoice_text")
        signature = meta.get("signature")
        check(isinstance(signature, str) and re.fullmatch(r"[0-9a-f]{208}", signature), "unsigned")
        data = meta.get("data")
        check(isinstance(data, dict), "bad_metadata")
        h = data.get("payment_hash")
        check(isinstance(h, str) and HASH.fullmatch(h), "wrong_hash")
        attrs = {}
        check(isinstance(data.get("attrs"), list), "no_attributes")
        for pair in data["attrs"]:
            check(isinstance(pair, dict) and len(pair) == 1, "bad_attribute")
            key, value = next(iter(pair.items()))
            check(key not in attrs, "ambiguous_attribute")
            attrs[key] = value
        check("udt_script" not in attrs and "udt_type_script" not in attrs, "not_ckb")
        for part in (meta, data):
            check("udt_script" not in part and "udt_type_script" not in part, "not_ckb")
        check(attrs.get("description") == label, "wrong_reference")
        check(node_key(attrs.get("payee_public_key")) == peer, "wrong_payee")
        # The FNN-issued text and every invoice field (including any extensions)
        # remain fixed. Object key order is immaterial; arrays are not reordered.
        canonical = json.dumps(meta, sort_keys=True, allow_nan=False, separators=(",", ":"))
        return Bill(text, h, PRICE, "Fibt", uint(data.get("timestamp")), uint(attrs.get("expiry_time")),
                    label, peer, hashlib.sha256(canonical.encode()).hexdigest())

    def _read(self, expected, peer):
        result = self.receiver.call("get_invoice", {"payment_hash": expected.payment_hash})
        actual = self.decode(result.get("invoice"), result.get("invoice_address"), peer, expected.label)
        check(actual == expected, "invoice_changed")
        status = result.get("status")
        check(status in ("Open", "Received", "Paid", "Expired", "Cancelled"), "unknown_status")
        return Observation(actual, status)

    def issue(self, reference, slot, now, ttl):
        peer = self.identify()
        label = label_for(reference, slot)
        result = self.receiver.call("new_invoice", {
            "currency": "Fibt", "amount": hex(PRICE), "description": label, "expiry": hex(ttl),
            "allow_mpp": False,
        })
        text = result.get("invoice_address")
        bill = self.decode(result.get("invoice"), text, peer, label)
        check(bill.ttl == ttl and now <= bill.issued_ms // 1000 <= now + 15, "untrusted_clock")
        # Parse with the configured issuer. Our checksum is not a signature test.
        parsed = self.receiver.call("parse_invoice", {"invoice": text})
        check(self.decode(parsed.get("invoice"), text, peer, label) == bill, "parse_mismatch")
        # No orphan, old Paid invoice, or pre-existing terminal state may enter a new hold.
        check(self._read(bill, peer).invoice_status == "Open", "not_fresh")
        return bill

    def observe(self, expected):
        peer = self.identify()
        check(peer == expected.receiver, "merchant_changed")
        return self._read(expected, peer)
