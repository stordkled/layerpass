"""Real loopback transport to a single, nonpayable HTTP receiver double."""
from pathlib import Path
import tempfile
import threading
import unittest

from app import LocalApp
from fiber import Merchant, PRICE
from ledger import Ledger, SLOT
from tests.receiver_fixture import KEY, form_text, run_receiver
from tests.test_app import Session
from tests.test_ledger import Clock


class ReceiverLoopback(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        node = self.enterContext(run_receiver(self.clock))
        self.fnn = node.fixture
        receiver = Merchant(node.server_port, expected_key=KEY)
        self.db = Ledger(Path(self.temp) / "bench.sqlite", receiver, clock=self.clock)
        self.db.pin_merchant(receiver.identify())
        self.server = self.enterContext(LocalApp(self.db, 0))
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.shutdown)
        self.user = Session(self.server)
        self.slot = self.user.get()["slots"][1]["start"]

    def issue(self):
        status, item, _ = self.user.take(self.slot)
        self.assertEqual(status, 200)
        current = item["current"]
        self.ref = current["id"]
        self.assertEqual(current["state"], "OPEN")
        self.assertTrue(current["invoice"])
        return current

    def poll(self):
        status, item, _ = self.user.request("/api/check", {"ref": self.ref})
        self.assertEqual(status, 200)
        return item["current"]

    def bad(self, edit):
        self.issue()
        self.fnn.set_status("Paid")

        def change(result):
            edit(result)
            return result
        self.fnn.on_read = change
        current = self.poll()
        self.assertEqual(current["state"], "REVIEW")
        self.assertIsNone(current["ticket"])
        self.assertIsNone(current["invoice"])
        self.fnn.on_read = lambda row: row
        self.assertEqual(self.poll()["state"], "REVIEW")

    def test_single_receiver_without_sender_works(self):
        self.issue()
        self.fnn.set_status("Received")
        pending = self.poll()
        self.assertEqual(pending["state"], "RECEIVED")
        self.assertIsNone(pending["ticket"])
        self.assertIsNone(pending["invoice"])
        self.fnn.set_status("Paid")
        paid = self.poll()
        self.assertEqual(paid["state"], "BOOKED")
        self.assertTrue(paid["ticket"])
        self.assertEqual(self.poll()["ticket"], paid["ticket"])
        self.assertEqual(self.fnn.calls.count("new_invoice"), 1)
        self.assertEqual(set(self.fnn.calls), {"node_info", "new_invoice", "parse_invoice", "get_invoice"})
        self.assertNotIn("fee", paid)
        self.assertEqual(sum(e["state"] == "BOOKED" for e in paid["events"]), 1)

    def test_wrong_amount_is_not_success(self):
        self.bad(lambda x:x["invoice"].update(amount=hex(PRICE-1)))

    def test_amount_cannot_be_coerced(self):
        self.bad(lambda x:x["invoice"].update(amount=True))

    def test_changed_hash_is_not_success(self):
        self.bad(lambda x:x["invoice"]["data"].update(payment_hash="0x"+"f"*64))

    def test_changed_encoding_is_not_success(self):
        self.bad(lambda x:x.update(invoice_address=form_text("foreign")))

    def test_wrong_slot_despite_same_payment_hash(self):
        self.bad(lambda x:x["invoice"]["data"]["attrs"][1].update(
            description=f"LayerPass / P1 / {self.slot+SLOT} UTCs / {self.ref}"))

    def test_wrong_reservation_despite_same_slot(self):
        self.bad(lambda x:x["invoice"]["data"]["attrs"][1].update(
            description=f"LayerPass / P1 / {self.slot} UTCs / " + "0"*24))

    def test_changed_expiry_is_not_success(self):
        self.bad(lambda x:x["invoice"]["data"]["attrs"][2].update(expiry_time=hex(181)))

    def test_changed_timestamp_is_not_success(self):
        self.bad(lambda x:x["invoice"]["data"].update(timestamp=hex(self.clock.t*1000+1)))

    def test_different_payee_is_not_success(self):
        self.bad(lambda x:x["invoice"]["data"]["attrs"][0].update(payee_public_key="02"+"4"*64))

    def test_unknown_status_is_not_success(self):
        self.bad(lambda x:x.update(status="Success"))

    def test_changed_signed_metadata_is_not_success(self):
        self.bad(lambda x:x["invoice"].update(signature="b"*208))

    def test_previous_paid_hash_never_imported_as_new_invoice(self):
        self.fnn.initial = "Paid"
        cur=self.user.take(self.slot)[1]["current"]
        self.assertEqual(cur["state"],"REVIEW")
        self.assertIsNone(cur["ticket"])
        self.assertIsNone(cur["invoice"])

    def test_receiver_changes_chain(self):
        self.issue()
        self.fnn.chain="0x"+"8"*64
        self.fnn.set_status("Paid")
        self.assertEqual(self.poll()["state"], "REVIEW")

    def test_receiver_changes_identity_after_start(self):
        self.fnn.pubkey="02"+"3"*64
        cur=self.user.take(self.slot)[1]["current"]
        self.assertEqual(cur["state"],"REVIEW")
        self.assertNotIn("new_invoice", self.fnn.calls)

    def test_timeout_then_verified_expired_opens_slot(self):
        cur=self.issue()
        self.clock.t=cur["deadline"]+1
        self.fnn.offline=True
        self.assertEqual(self.poll()["state"],"CHECK")
        self.fnn.offline=False
        self.assertEqual(self.poll()["state"],"CHECK")
        second=Session(self.server);second.get()
        self.assertEqual(second.take(self.slot)[0],409)
        self.fnn.set_status("Expired")
        self.assertEqual(self.poll()["state"],"EXPIRED")
        self.assertEqual(second.take(self.slot)[1]["current"]["state"],"OPEN")

    def test_late_paid_despite_prior_open_stays_quarantined(self):
        cur=self.issue()
        self.clock.t=cur["deadline"]
        self.fnn.set_status("Paid")
        late=self.poll()
        self.assertEqual(late["state"],"REVIEW")
        self.assertIsNone(late["ticket"])

    def test_retired_hash_cannot_displace_new_customer(self):
        first=self.issue()
        self.fnn.set_status("Cancelled")
        self.assertEqual(self.poll()["state"],"CANCELLED")
        second=Session(self.server);second.get()
        other=second.take(self.slot)[1]["current"]
        self.fnn.set_status("Paid", first["payment_hash"])
        self.server.reconcile_once()
        self.assertEqual(self.poll()["state"],"REVIEW")
        self.assertEqual(second.get()["current"]["state"],"OPEN")
        self.fnn.set_status("Paid", other["payment_hash"])
        self.server.reconcile_once()
        self.assertEqual(second.get()["current"]["state"],"BOOKED")
        self.assertIsNone(self.poll()["ticket"])

    def test_other_browser_never_gets_invoice_or_code(self):
        current=self.issue()
        other=Session(self.server);other.get()
        def denied():
            self.assertIsNone(other.get()["current"])
            for path in ("/api/state?ref=","/api/invoice-qr?ref="):
                status, body, _ = other.request(path+self.ref)
                self.assertEqual(status,404)
                self.assertNotIn(current["invoice"],str(body))
            self.assertEqual(other.request("/api/check",{"ref":self.ref})[0],404)
        denied()
        self.fnn.set_status("Paid")
        self.assertTrue(self.poll()["ticket"])
        denied()
