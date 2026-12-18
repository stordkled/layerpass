"""SQLite-backed, single-printer reservation state machine. All timestamps are UTC seconds."""

from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path
import hashlib
import json
import re
import secrets
import sqlite3
import time

from fiber import PRICE, HASH, Bill, Observation, Inconsistent, Unavailable, label_for

SLOT = 600
WINDOW = 8
HOLD = 180
WAITING = ("OPEN", "RECEIVED", "CHECK")
RELEASED = ("EXPIRED", "CANCELLED")
FINAL = ("BOOKED", "USED", "REVIEW")
TEST_HASH = "0x7e9985cbe0995ab82a23085c93e8392af7149c6c51f35c9bda67ec9e9c2e240a"
HISTORICAL = {TEST_HASH, "0x3f4bb84783f972d8106552e8ec2a3d04d3a8595d32796eb7374b05db037329da"}
REF = re.compile(r"[a-f0-9]{24}")
NONCE = re.compile(r"[a-f0-9]{32}")
USER_ACTIONS = frozenset(("pay", "receive", "expire", "outage"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reservation (
  id TEXT PRIMARY KEY, owner TEXT NOT NULL, nonce TEXT NOT NULL, slot INTEGER NOT NULL,
  created INTEGER NOT NULL, deadline INTEGER NOT NULL, updated INTEGER NOT NULL,
  state TEXT NOT NULL CHECK(state IN
    ('ISSUING','OPEN','RECEIVED','CHECK','BOOKED','USED','EXPIRED','CANCELLED','REVIEW')),
  active INTEGER NOT NULL CHECK(active IN (0,1)),
  bill TEXT, payment_hash TEXT UNIQUE, invoice_key TEXT UNIQUE, ticket TEXT UNIQUE, detail TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 0,
  UNIQUE(owner,nonce),
  CHECK((state NOT IN ('BOOKED','USED')) OR (ticket IS NOT NULL AND payment_hash IS NOT NULL)),
  CHECK((state NOT IN ('EXPIRED','CANCELLED')) OR (active=0))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_slot ON reservation(slot) WHERE active=1;
CREATE INDEX IF NOT EXISTS by_owner ON reservation(owner,created);
CREATE TRIGGER IF NOT EXISTS bind_identity
BEFORE UPDATE OF id,owner,nonce,slot,created ON reservation
BEGIN SELECT RAISE(ABORT,'immutable reservation identity'); END;
CREATE TRIGGER IF NOT EXISTS bind_invoice
BEFORE UPDATE OF bill,deadline,payment_hash,invoice_key ON reservation
WHEN OLD.bill IS NOT NULL OR OLD.state <> 'ISSUING'
BEGIN SELECT RAISE(ABORT,'immutable issued invoice'); END;
CREATE TRIGGER IF NOT EXISTS bind_pass
BEFORE UPDATE OF ticket ON reservation
WHEN OLD.ticket IS NOT NULL AND NEW.ticket IS NOT OLD.ticket
BEGIN SELECT RAISE(ABORT,'pass cannot be replaced'); END;
CREATE TABLE IF NOT EXISTS sandbox_node (
  id TEXT PRIMARY KEY REFERENCES reservation(id), status TEXT NOT NULL, simulated_settlements INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS event (
  seq INTEGER PRIMARY KEY, reservation_id TEXT NOT NULL REFERENCES reservation(id),
  time INTEGER NOT NULL, from_state TEXT, to_state TEXT NOT NULL, detail TEXT NOT NULL
);
"""

class Problem(Exception):
    def __init__(self, code, status=409):
        super().__init__(code)
        self.code, self.status = code, status


def read_bill(row):
    return Bill(**json.loads(row["bill"]))


def issue_demo(reference, slot, now, ttl):
    tag = "demo." + reference
    digest = "0x" + hashlib.sha256((tag + secrets.token_hex(16)).encode()).hexdigest()
    return Bill(tag, digest, PRICE, "DEMO", now * 1000, ttl, label_for(reference, slot),
                "sample_printer", hashlib.sha256(tag.encode()).hexdigest())


def bound(row, bill):
    """The invoice is a commitment to this exact resource, time and reservation."""
    return (
        isinstance(bill, Bill) and type(bill.amount) is int and bill.amount == PRICE
        and bill.payment_hash == row["payment_hash"] and bill.payment_hash not in HISTORICAL
        and bill.label == label_for(row["id"], row["slot"])
        and row["invoice_key"] == hashlib.sha256(bill.encoded.encode()).hexdigest()
        and row["deadline"] == min(row["created"] + bill.ttl, bill.expires)
        and row["created"] <= bill.issued_ms // 1000 < row["deadline"] < row["slot"]
        and row["slot"] % SLOT == 0
    )


def classify(row, fact, now):
    """One receiver. No client-supplied payment proof and no sender dependency.

    get_invoice does not attest a settlement timestamp. Count the first verified
    observation inside our hold, never a claimed payment time or a later retry.
    """
    state, deadline = row["state"], row["deadline"]
    if now < max(row["created"], row["updated"]):
        return "REVIEW", "clock_regression"
    if fact is None:
        if state in RELEASED:
            return state, row["detail"]
        if now >= deadline or row["detail"] == "local_deadline_passed":
            return "CHECK", "local_deadline_passed"
        if state == "RECEIVED" or row["detail"] == "receiver_pending":
            return "CHECK", "receiver_pending"
        return "CHECK", "verification_pending"
    original = read_bill(row)
    if (not isinstance(fact, Observation) or fact.bill != original or
            not bound(row, original) or not bound(row, fact.bill)):
        return "REVIEW", "invoice_changed"
    status = fact.invoice_status
    if state in RELEASED:
        if status in ("Cancelled", "Expired"):
            return state, row["detail"]
        return "REVIEW", "late_or_conflicting"
    if state not in WAITING or not row["active"] or now < original.issued_ms // 1000:
        return "REVIEW", "invalid_binding"
    if status == "Paid":
        if now >= deadline or row["detail"] == "local_deadline_passed":
            return "REVIEW", "late_or_conflicting"
        return "BOOKED", "receiver_confirmed"
    if status in ("Expired", "Cancelled"):
        if status == "Expired" and original.currency == "Fibt" and now < original.expires:
            return "REVIEW", "premature_expiry"
        return status.upper(), "issuer_terminal"
    if status not in ("Open", "Received"):
        return "REVIEW", "unknown_observation"
    if now >= deadline or row["detail"] == "local_deadline_passed":
        return "CHECK", "local_deadline_passed"
    if status == "Received":
        return "RECEIVED", "receiver_pending"
    if state == "RECEIVED" or row["detail"] == "receiver_pending":
        return "REVIEW", "status_regression"
    return "OPEN", "awaiting_payment"


class Ledger:
    def __init__(self, db, provider=None, *, clock=time.time, hold=HOLD):
        if type(hold) is not int or not 15 <= hold <= 300:
            raise ValueError("hold must be 15–300 seconds")
        if provider is not None and hold != HOLD:
            raise ValueError("testnet invoices use a fixed 180-second window")
        self.provider = provider
        self.mode = "merchant" if provider is not None else "sandbox"
        self.db, self.clock, self.hold = str(db), clock, hold
        Path(self.db).parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with closing(sqlite3.connect(self.db, isolation_level=None, timeout=8)) as con:
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone():
                version = con.execute("SELECT value FROM meta WHERE key='version'").fetchone()
                if version != ("2",):
                    raise ValueError("choose a fresh v2 database; old ledgers are never migrated")
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(SCHEMA)
            con.execute("INSERT OR IGNORE INTO meta VALUES ('version','2')")
            con.execute("INSERT OR IGNORE INTO meta VALUES ('mode',?)", (self.mode,))
            if con.execute("SELECT value FROM meta WHERE key='mode'").fetchone()[0] != self.mode:
                raise ValueError("sandbox/testnet must use separate databases")

    def pin_merchant(self, peer):
        """Pin the configured receiver across restarts, not just individual invoices."""
        if self.mode != "merchant":
            raise ValueError("no receiver in sandbox")
        with self.connection(write=True) as con:
            con.execute("INSERT OR IGNORE INTO meta VALUES ('merchant',?)", (peer,))
            if con.execute("SELECT value FROM meta WHERE key='merchant'").fetchone()[0] != peer:
                raise Inconsistent("merchant_changed")

    def now(self):
        return int(self.clock())

    @contextmanager
    def connection(self, *, write=False):
        con = sqlite3.connect(self.db, isolation_level=None, timeout=8)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()

    @staticmethod
    def _row(con, ident, owner=None):
        row = con.execute("SELECT * FROM reservation WHERE id=?", (ident,)).fetchone()
        if row is None or (owner is not None and row["owner"] != owner):
            raise Problem("not_found", 404)
        return row

    @staticmethod
    def slots(now):
        first = (now // SLOT + 1) * SLOT
        return range(first, first + WINDOW * SLOT, SLOT)

    def _transition(self, con, row, state, detail):
        if state == row["state"] and row["detail"] == detail:
            return row
        ident, active = row["id"], row["active"]
        if state in RELEASED:
            active = 0
        if state == "REVIEW" and not active:
            # Never displace a different reservation after a late settlement.
            active = int(not con.execute(
                "SELECT 1 FROM reservation WHERE slot=? AND active=1", (row["slot"],)
            ).fetchone())
        ticket = row["ticket"]
        if state == "BOOKED" and not ticket:
            ticket = secrets.token_hex(6).upper()
        stamp = self.now()
        con.execute("""UPDATE reservation SET state=?,detail=?,active=?,ticket=?,
                     updated=?,version=version+1 WHERE id=?""",
                    (state, detail, active, ticket, stamp, ident))
        con.execute("INSERT INTO event(reservation_id,time,from_state,to_state,detail) VALUES (?,?,?,?,?)",
                    (ident, stamp, row["state"], state, detail))
        return self._row(con, ident)

    def _reconcile_stale(self, slot, owner):
        with self.connection() as con:
            rows = con.execute("""SELECT * FROM reservation WHERE active=1 AND (slot=? OR owner=?)
                                AND state IN ('ISSUING','OPEN','RECEIVED','CHECK')
                                AND (deadline<=? OR (state='ISSUING' AND updated<=?))""",
                               (slot, owner, self.now(), self.now() - 45)).fetchall()
        for row in rows:
            self.check(row["owner"], row["id"])

    def reserve(self, owner, slot, nonce):
        if type(slot) is not int or slot < 0 or slot > 2**53 or not isinstance(nonce, str) or not NONCE.fullmatch(nonce):
            raise Problem("bad_input", 400)
        self._reconcile_stale(slot, owner)
        with self.connection(write=True) as con:
            prev = con.execute("SELECT * FROM reservation WHERE owner=? AND nonce=?", (owner, nonce)).fetchone()
            if prev:
                if prev["slot"] != slot:
                    raise Problem("idempotency_conflict")
                return prev["id"]
            now = self.now()
            if slot not in self.slots(now) or slot < now + self.hold + 15:
                raise Problem("too_late")
            if con.execute("SELECT 1 FROM reservation WHERE slot=? AND active=1", (slot,)).fetchone():
                raise Problem("slot_taken")
            if con.execute("""SELECT 1 FROM reservation WHERE owner=? AND active=1 AND
                            state IN ('ISSUING','OPEN','RECEIVED','CHECK')""", (owner,)).fetchone():
                raise Problem("resolve_first")
            ident = secrets.token_hex(12)
            con.execute("""INSERT INTO reservation
                         (id,owner,nonce,slot,created,deadline,updated,state,active,detail)
                         VALUES (?,?,?,?,?,?,?,'ISSUING',1,'issuing')""",
                        (ident, owner, nonce, slot, now, now + self.hold, now))
            con.execute("INSERT INTO event(reservation_id,time,to_state,detail) VALUES (?,?,'ISSUING','issuing')",
                        (ident, now))
        # Do not hold SQLite's write lock across a node call. A durable intent
        # and a partial unique index already exclude every competing reservation.
        try:
            issue = self.provider.issue if self.provider else issue_demo
            bill = issue(ident, slot, now, self.hold)
            if (not isinstance(bill, Bill) or type(bill.amount) is not int or bill.amount != PRICE or
                    bill.currency != ("Fibt" if self.provider else "DEMO") or
                    bill.label != label_for(ident, slot) or not HASH.fullmatch(bill.payment_hash)
                    or not isinstance(bill.encoded, str) or not bill.encoded or not bill.receiver
                    or type(bill.ttl) is not int or bill.ttl != self.hold or type(bill.issued_ms) is not int
                    or bill.payment_hash in HISTORICAL or not now <= bill.issued_ms // 1000 <= min(now + 15, self.now())):
                raise Inconsistent("invalid_issue")
            with self.connection(write=True) as con:
                row = self._row(con, ident)
                if row["state"] != "ISSUING":
                    return ident
                if min(row["deadline"], bill.expires) <= self.now():
                    raise Inconsistent("late_issue")
                if self.provider:
                    pinned = con.execute("SELECT value FROM meta WHERE key='merchant'").fetchone()
                    if pinned and pinned[0] != bill.receiver:
                        raise Inconsistent("wrong_merchant")
                con.execute("UPDATE reservation SET payment_hash=?,invoice_key=?,bill=?,deadline=? WHERE id=?",
                            (bill.payment_hash, hashlib.sha256(bill.encoded.encode()).hexdigest(),
                             json.dumps(asdict(bill)), min(row["deadline"], bill.expires), ident))
                if not self.provider:
                    con.execute("INSERT INTO sandbox_node VALUES (?,'Open',0)", (ident,))
                self._transition(con, row, "OPEN", "awaiting_payment")
        except (Unavailable, Inconsistent, sqlite3.IntegrityError, TypeError, ValueError):
            with self.connection(write=True) as con:
                row = self._row(con, ident)
                if row["state"] == "ISSUING":
                    self._transition(con, row, "REVIEW", "invoice_unverified")
        return ident

    def _sample(self, con, row):
        stat = con.execute("SELECT status FROM sandbox_node WHERE id=?", (row["id"],)).fetchone()[0]
        if stat == "Offline":
            return None
        if self.now() >= row["deadline"] and stat == "Open":
            con.execute("UPDATE sandbox_node SET status='Expired' WHERE id=?", (row["id"],))
            stat = "Expired"
        bill = read_bill(row)
        return Observation(bill, stat)

    def check(self, owner, ident):
        with self.connection() as con:
            snapshot = self._row(con, ident, owner)
            if snapshot["state"] in FINAL:
                return snapshot["state"]
        if snapshot["state"] == "ISSUING":
            with self.connection(write=True) as con:
                row = self._row(con, ident, owner)
                if row["state"] == "ISSUING" and self.now() - row["created"] >= 45:
                    row = self._transition(con, row, "REVIEW", "invoice_unverified")
                return row["state"]
        mismatch, fact = False, None
        if self.provider:
            try:
                expected = read_bill(snapshot)
                if not bound(snapshot, expected):
                    raise Inconsistent("reservation_mismatch")
                fact = self.provider.observe(expected)
            except Unavailable:
                pass
            except (Inconsistent, ValueError, TypeError, AttributeError, RecursionError):
                mismatch = True
        with self.connection(write=True) as con:
            row = self._row(con, ident, owner)
            if row["state"] in FINAL:
                return row["state"]
            if row["version"] != snapshot["version"]:
                if row["state"] in RELEASED and fact is not None and fact.invoice_status == "Paid":
                    return self._transition(con, row, "REVIEW", "late_or_conflicting")["state"]
                return row["state"]
            if not self.provider:
                fact = self._sample(con, row)
            state, detail = ("REVIEW", "invoice_changed") if mismatch else classify(row, fact, self.now())
            if state in WAITING and self.now() >= row["slot"]:
                # Never hold the customer in limbo forever. The old slot is still
                # quarantined, not returned for sale on the authority of a timer.
                state, detail = "REVIEW", "slot_elapsed"
            return self._transition(con, row, state, detail)["state"]

    def simulate(self, owner, ident, action):
        if self.provider is not None:
            raise Problem("not_found", 404)
        if action not in USER_ACTIONS:
            raise Problem("bad_input", 400)
        with self.connection(write=True) as con:
            row = self._row(con, ident, owner)
            if row["state"] not in WAITING:
                if row["state"] in ("BOOKED", "USED") and action == "pay":
                    return row["state"]
                raise Problem("terminal")
            stat = con.execute("SELECT status FROM sandbox_node WHERE id=?", (ident,)).fetchone()[0]
            if stat in ("Paid", "Expired", "Cancelled"):
                pass
            elif self.now() >= row["deadline"]:
                if stat == "Open" or action == "expire":
                    con.execute("UPDATE sandbox_node SET status='Expired' WHERE id=?", (ident,))
            else:
                updated = {"pay":"Paid", "expire":"Expired", "receive":"Received", "outage":"Offline"}[action]
                if stat == "Received" and updated == "Offline":
                    raise Problem("terminal")
                con.execute("""UPDATE sandbox_node SET status=?,
                             simulated_settlements=simulated_settlements+? WHERE id=?""",
                            (updated, int(updated == "Paid"), ident))
        return self.check(owner, ident)

    def redeem(self, ticket):
        """Operator CLI only. No machine I/O. A successful scan is one atomic counter change."""
        if not isinstance(ticket, str) or not re.fullmatch("[A-F0-9]{12}", ticket):
            raise Problem("invalid_pass", 400)
        with self.connection(write=True) as con:
            row = con.execute("SELECT * FROM reservation WHERE ticket=?", (ticket,)).fetchone()
            if not row or row["state"] != "BOOKED" or not row["active"]:
                raise Problem("invalid_pass")
            if not row["slot"] <= self.now() < row["slot"] + SLOT:
                raise Problem("outside_window")
            self._transition(con, row, "USED", "admitted")
            return row["slot"]

    def open_invoice(self, owner, ident):
        """Never return raw or QR text to another browser or from stale state."""
        with self.connection() as con:
            row = self._row(con, ident, owner)
            if (not self.provider or row["state"] != "OPEN" or not row["active"]
                    or not row["updated"] <= self.now() < row["deadline"] or not row["bill"]):
                raise Problem("not_found", 404)
            bill = read_bill(row)
            if not bound(row, bill):
                raise Problem("not_found", 404)
            return bill.encoded

    def dashboard(self, owner, focus=None):
        now = self.now()
        with self.connection() as con:
            occupied = {r["slot"]: r for r in con.execute(
                "SELECT * FROM reservation WHERE active=1 AND slot>=?", (now - SLOT,))}
            slots = []
            for slot in self.slots(now):
                r = occupied.get(slot)
                if r is not None:
                    status = "mine" if r["owner"] == owner else "taken"
                else:
                    status = "closed" if slot < now + self.hold + 15 else "free"
                slots.append({"start":slot, "status":status, "ref":r["id"] if status == "mine" else None})
            recent = con.execute("""SELECT * FROM reservation WHERE owner=?
                                   ORDER BY created DESC,rowid DESC LIMIT 12""", (owner,)).fetchall()
            passes = [{"id": r["id"], "state": r["state"], "slot": r["slot"]} for r in recent]
            if focus:
                row = self._row(con, focus, owner)
            else:
                row = next((r for r in recent if r["state"] in (*WAITING, "ISSUING")), recent[0] if recent else None)
            current = None
            if row:
                current = {k:row[k] for k in ("id","state","slot","created","deadline","updated","ticket","detail")}
                if row["state"] != "BOOKED" or now >= row["slot"] + SLOT:
                    current["ticket"] = None
                current["payment_hash"] = row["payment_hash"] if self.provider else None
                current["invoice"] = None
                if (self.provider and row["state"] == "OPEN" and row["active"] and
                        row["bill"] and row["updated"] <= now < row["deadline"]):
                    bill = read_bill(row)
                    if bound(row, bill):
                        current["invoice"] = bill.encoded
                current["events"] = [dict(r) for r in con.execute(
                    """SELECT time,to_state AS state,detail FROM event WHERE reservation_id=?
                       ORDER BY seq DESC LIMIT 10""",(row["id"],))][::-1]
        return {"now":now, "mode":self.mode, "hold":self.hold, "duration":SLOT, "price":PRICE,
                "slots":slots, "current":current, "recent":passes}
