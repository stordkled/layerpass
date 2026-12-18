"""Behavioral invariants, including real SQLite contention and deterministic clocks."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import secrets
import sqlite3
import tempfile
import threading
import unittest

from fiber import PRICE, Bill, Observation, Inconsistent, Unavailable, label_for
from ledger import Ledger, Problem, TEST_HASH, SLOT, read_bill


class Clock:
    def __init__(self):
        self.t = 1797258000  # 2026-12-14 23:20 JST
    def __call__(self):
        return self.t


class IssuerFixture:
    """No RPC, funds or real invoices. Shape-equivalent trusted boundary."""
    def __init__(self):
        self.calls = 0
        self.reply = lambda b: Observation(b, "Open")
        self.override = lambda b: b

    def issue(self, ident, slot, now, ttl):
        self.calls += 1
        return self.override(Bill("invoice-fixture:"+ident, "0x"+secrets.token_hex(32), PRICE, "Fibt",
                                  now*1000, ttl, label_for(ident,slot), "C", "f"*64))

    def observe(self,bill):
        return self.reply(bill)


def paid(bill):
    return Observation(bill, "Paid")


def unreachable(_):
    raise Unavailable("node_missing")


def broken(_):
    raise Inconsistent("changed_record")


def together(count, action):
    start = threading.Barrier(count)
    def run(i):
        start.wait(timeout=12)
        try:
            return ("ok", action(i))
        except Problem as err:
            return ("error", err.code)
    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(run, range(count)))


class Fixture(unittest.TestCase):
    use_issuer = False

    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.clock = Clock()
        self.path = Path(self.home.name)/"ledger.sqlite"
        self.issuer = IssuerFixture() if self.use_issuer else None
        self.db = Ledger(self.path, self.issuer, clock=self.clock)
        self.slot = self.db.slots(self.clock())[1]

    def book(self, owner='me', slot=None, nonce='a'*32):
        return self.db.reserve(owner, self.slot if slot is None else slot, nonce)

    def dashboard(self, owner='me', focus=None):
        return self.db.dashboard(owner,focus)

    def current(self, owner='me', focus=None):
        return self.dashboard(owner, focus)["current"]

    def assert_problem(self, code, call, *args, **kwargs):
        with self.assertRaises(Problem) as ctx:
            call(*args, **kwargs)
        self.assertEqual(ctx.exception.code,code)


class TestReservations(Fixture):
    def test_initial(self):
        state=self.dashboard()
        self.assertEqual(state["mode"],"sandbox")
        self.assertEqual(state["duration"],600)
        self.assertEqual([s["start"] for s in state["slots"]], list(self.db.slots(self.clock())))
        self.assertEqual(len(state["slots"]),8)
        self.assertIsNone(state["current"])
        self.assertEqual(state["price"], 100_000_000)

    def test_no_float_string_bool_or_forged_time(self):
        for value in [float(self.slot),str(self.slot),True,{"start":self.slot},-10,2**100,None]:
            self.assert_problem("bad_input",self.book,slot=value if value is not None else [])
        for value in [self.slot+1,self.clock(),self.slot+100*SLOT]:
            self.assert_problem("too_late",self.book,slot=value)
        self.assertIsNone(self.current())

    def test_cutoff(self):
        self.clock.t = self.slot - 194
        self.assert_problem("too_late",self.book)
        self.assertEqual(self.dashboard()["slots"][0]["status"],"closed")
        self.clock.t -= 1
        self.assertTrue(self.book())

    def test_nonce_must_be_strong_shape(self):
        for nonce in ("",1,[],None,"a"*31,"A"*32,"💧"*32):
            self.assert_problem("bad_input", self.book, nonce=nonce)

    def test_hold_replay(self):
        ident=self.book()
        self.assertEqual(self.book(),ident)
        self.assertEqual(self.current()["state"],"OPEN")
        self.assertEqual(len(self.dashboard()["recent"]),1)

    def test_nonce_cannot_be_retargeted(self):
        self.book()
        self.assert_problem("idempotency_conflict",self.book,slot=self.slot+SLOT)

    def test_same_or_different_browser_cannot_take_same_slot(self):
        self.book()
        self.assert_problem("slot_taken",self.book,nonce="b"*32)
        self.assert_problem("slot_taken",self.book,"other")

    def test_owner_cannot_hold_two_pending_slots(self):
        self.book()
        self.assert_problem("resolve_first",self.book,slot=self.slot+SLOT,nonce="c"*32)
        self.assertTrue(self.book("other",self.slot+SLOT))

    def test_32_contenders_only_one_wins(self):
        results=together(32,lambda i:self.book("request-"+str(i)))
        self.assertEqual(sum(1 for kind,_ in results if kind=="ok"),1)
        self.assertEqual(results.count(("error","slot_taken")),31)

    def test_repeated_requests_same_identity_create_one_booking(self):
        results=together(16,lambda _:self.book())
        self.assertEqual(len(set(results)),1)
        self.assertEqual(results[0][0],"ok")

    def test_competitor_cannot_read_or_act_on_receipt(self):
        ident=self.book()
        self.assert_problem("not_found",self.db.check,"stranger",ident)
        self.assert_problem("not_found",self.db.simulate,"stranger",ident,"pay")
        self.assert_problem("not_found",self.current,"stranger",ident)
        self.assertNotIn(ident,str(self.dashboard("stranger")))

    def test_no_live_invoice_and_no_fiber_hash_in_simulation(self):
        self.book()
        self.assertIsNone(self.current()["payment_hash"])
        self.assertIsNone(self.current()["invoice"])

    def test_duplicate_observations_do_not_double_charge_or_issue(self):
        ident=self.book()
        results=together(20,lambda _:self.db.simulate("me",ident,"pay"))
        self.assertEqual(results.count(("ok","BOOKED")),20)
        before=self.current()
        self.assertTrue(before["ticket"])
        self.assertEqual(self.db.check("me",ident),"BOOKED")
        self.assertEqual(self.current(),before)
        self.assertEqual(sum(e["state"]=='BOOKED' for e in before["events"]),1)
        with self.db.connection() as con:
            self.assertEqual(con.execute("SELECT simulated_settlements FROM sandbox_node").fetchone()[0],1)

    def test_paid_cannot_be_expired_by_client(self):
        ident=self.book()
        self.db.simulate("me",ident,"pay")
        self.assert_problem("terminal",self.db.simulate,"me",ident,"expire")
        self.assertEqual(self.current()["state"],"BOOKED")

    def test_restart_same_pass(self):
        ident=self.book()
        self.db.simulate("me",ident,"pay")
        previous=self.current()
        self.db=Ledger(self.path,clock=self.clock)
        self.assertEqual(self.current(),previous)
        self.assert_problem("slot_taken",self.book,"new")

    def test_exact_deadline_nonpayment_releases_only_once(self):
        ident=self.book()
        self.clock.t += 179
        self.assertEqual(self.db.check('me',ident),'OPEN')
        self.clock.t += 1
        self.assertEqual(self.db.check('me',ident),'EXPIRED')
        self.assertEqual(self.db.check('me',ident),'EXPIRED')
        self.assertIsNone(self.current()["ticket"])
        self.assertNotEqual(self.book("next"),ident)
        self.assertEqual(self.book(),ident)
        self.assertEqual(self.current()["state"],"EXPIRED")

    def test_stale_session_closed_and_another_customer_arrives(self):
        self.book()
        self.clock.t += 181
        self.book("other")
        self.assertEqual(self.current()["state"],"EXPIRED")
        self.assertEqual(self.current("other")["state"],"OPEN")

    def test_demo_cannot_create_payment_after_clock_lapse(self):
        ident=self.book()
        self.clock.t+=181
        self.assertEqual(self.db.simulate("me",ident,"pay"),"EXPIRED")
        self.assertIsNone(self.current()["ticket"])
        with self.db.connection() as con:
            self.assertEqual(con.execute("SELECT simulated_settlements FROM sandbox_node").fetchone()[0],0)

    def test_expire_button_requires_subsequent_new_intent(self):
        ident=self.book()
        self.assertEqual(self.db.simulate("me",ident,"expire"),"EXPIRED")
        self.assert_problem("terminal",self.db.simulate,"me",ident,"pay")
        self.assertNotEqual(self.book(nonce="d"*32),ident)

    def test_observation_outage_keeps_slot(self):
        ident=self.book()
        self.assertEqual(self.db.simulate("me",ident,"outage"),"CHECK")
        self.clock.t+=197
        self.assertEqual(self.db.check("me",ident),"CHECK")
        self.assert_problem("slot_taken",self.book,"other")
        self.assertIsNone(self.current()["ticket"])

    def test_receiver_pending_not_paid(self):
        ident=self.book()
        self.assertEqual(self.db.simulate('me',ident,"receive"),"RECEIVED")
        self.assertIsNone(self.current()["ticket"])
        self.assertEqual(self.db.simulate('me',ident,"pay"),"BOOKED")

    def test_stuck_received_cannot_release_on_local_clock(self):
        ident=self.book()
        self.db.simulate("me",ident,"receive")
        self.clock.t+=200
        self.assertEqual(self.db.check("me",ident),"CHECK")
        self.assert_problem("slot_taken",self.book,"other")

    def test_pay_vs_expiry_race_serialized(self):
        ident=self.book()
        together(20,lambda i:self.db.simulate("me",ident,"pay" if i%2 else "expire"))
        r=self.current()
        with self.db.connection() as con:
            cnt=con.execute("SELECT simulated_settlements FROM sandbox_node").fetchone()[0]
        self.assertIn((r["state"],cnt,bool(r["ticket"])),[("BOOKED",1,True),("EXPIRED",0,False)])

    def test_code_one_use_during_exact_window(self):
        ident=self.book()
        self.db.simulate("me",ident,"pay")
        code=self.current()["ticket"]
        self.assert_problem("outside_window",self.db.redeem,code)
        self.clock.t=self.slot
        result=together(16,lambda _:self.db.redeem(code))
        self.assertEqual(result.count(("ok",self.slot)),1)
        self.assertEqual(result.count(("error","invalid_pass")),15)
        self.assertEqual(self.current()["state"],"USED")
        self.assertIsNone(self.current()["ticket"])
        self.assertEqual(self.db.check("me",ident),"USED")

    def test_code_dead_at_exact_end(self):
        ident=self.book()
        self.db.simulate("me",ident,"pay")
        code=self.current()["ticket"]
        self.clock.t=self.slot+SLOT
        self.assert_problem("outside_window",self.db.redeem,code)
        self.assertIsNone(self.current()["ticket"])

    def test_sandbox_database_not_reusable_in_testnet(self):
        with self.assertRaises(ValueError):
            Ledger(self.path,IssuerFixture(),clock=self.clock)


class TestIssuanceAndAttestation(Fixture):
    use_issuer=True

    def test_simulator_unreachable_in_merchant_mode(self):
        ident=self.book()
        self.assert_problem("not_found",self.db.simulate,"me",ident,"pay")
        self.assertEqual(self.current()["state"],"OPEN")

    def test_concurrent_same_intent_calls_provider_once(self):
        results=together(12,lambda _:self.book())
        self.assertEqual(self.issuer.calls,1)
        self.assertEqual(len(set(results)),1)

    def test_independent_readers_see_hold_during_slow_node(self):
        started,finish=threading.Event(),threading.Event()
        def block(b):
            started.set(); finish.wait(timeout=4); return b
        self.issuer.override=block
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.book)
            self.assertTrue(started.wait(timeout=3))
            self.assertEqual(self.current()["state"],"ISSUING")
            self.assert_problem("slot_taken",self.book,"other")
            finish.set()
            self.assertTrue(future.result(timeout=4))
        self.assertEqual(self.current()["state"],"OPEN")

    def test_issuance_crash_at_45_seconds_fails_closed(self):
        def stale(b):
            self.clock.t+=45
            self.assertEqual(self.db.check("me",self.current()["id"]),"REVIEW")
            return b
        self.issuer.override=stale
        self.book()
        self.assertEqual(self.current()["state"],"REVIEW")
        self.assertIsNone(self.current()["ticket"])
        self.assertIsNone(self.current()["invoice"])

    def test_lost_response_no_second_issue(self):
        self.issuer.override=unreachable
        ident=self.book()
        self.assertEqual(self.current()["state"],"REVIEW")
        self.assertEqual(self.book(),ident)
        self.assertEqual(self.issuer.calls,1)
        self.assert_problem("slot_taken",self.book,"other")

    def test_fixture_cannot_credit_archived_browser_route(self):
        self.issuer.override=lambda b:replace(b,payment_hash=TEST_HASH)
        self.book()
        self.assertEqual(self.current()["state"],"REVIEW")
        self.assertIsNone(self.current()["invoice"])

    def test_one_payment_hash_cannot_fund_two_slots(self):
        self.issuer.override=lambda b:replace(b,payment_hash="0x"+"f"*64)
        first=self.book()
        self.issuer.reply=paid
        self.db.check("me",first)
        self.book("second",slot=self.slot+SLOT)
        self.assertEqual(self.current()["state"],"BOOKED")
        self.assertEqual(self.current("second")["state"],"REVIEW")
        self.assertIsNone(self.current("second")["ticket"])

    def test_proven_paid_wrong_amount_or_asset_or_distinct_hash_never_issues(self):
        for field,value in (("amount",PRICE-1),("amount",PRICE+1),("currency","Fibb"),("currency","Fibd"),
                            ("ttl",100),("payment_hash","0x"+"8"*64),("receiver","X"),("fingerprint","e"*64)):
            with self.subTest(field=field,value=value):
                changed = lambda b: paid(replace(b,**{field:value}))
                self.issuer.reply=changed
                self.slot+=SLOT
                self.clock.t+=SLOT
                ident=self.book(nonce=secrets.token_hex(16))
                self.assertEqual(self.db.check("me",ident),"REVIEW")
                self.assertIsNone(self.current()["ticket"])

    def test_received_is_not_paid(self):
        ident=self.book()
        self.issuer.reply=lambda b: Observation(b,"Received")
        self.assertEqual(self.db.check("me",ident),"RECEIVED")
        self.assertIsNone(self.current()["invoice"])
        self.assertIsNone(self.current()["ticket"])

    def test_receiver_paid_without_sender_is_a_pass(self):
        ident=self.book()
        self.issuer.reply=paid
        self.assertEqual(self.db.check("me",ident),"BOOKED")
        self.assertTrue(self.current()["ticket"])
        self.assertNotIn("fee",self.current())

    def test_unknown_status_quarantined(self):
        self.issuer.reply=lambda b: Observation(b,"confirmed")
        self.assertEqual(self.db.check("me",self.book()),"REVIEW")

    def test_expires_only_with_authoritative_terminal(self):
        ident=self.book()
        self.clock.t+=181
        self.assertEqual(self.db.check("me",ident),"CHECK")
        self.assertIsNone(self.current()["invoice"])
        self.assert_problem("slot_taken",self.book,"other")
        self.issuer.reply=lambda b:Observation(b,"Expired")
        self.assertEqual(self.db.check("me",ident),"EXPIRED")
        self.assertNotEqual(self.book("other"),ident)

    def test_cancelled_issuer_no_pass(self):
        ident=self.book()
        self.issuer.reply=lambda b:Observation(b,"Cancelled")
        self.assertEqual(self.db.check("me",ident),"CANCELLED")
        self.assertIsNone(self.current()["ticket"])
        self.assertNotEqual(self.book("other"),ident)

    def test_no_double_allocation_after_late_receipt(self):
        ident=self.book()
        self.clock.t+=180
        self.issuer.reply=lambda b:Observation(b,"Expired")
        self.assertEqual(self.db.check("me",ident),"EXPIRED")
        replacement=self.book("fresh")
        self.issuer.reply=paid
        self.assertEqual(self.db.check("me",ident),"REVIEW")
        self.assertIsNone(self.current()["ticket"])
        self.assertEqual(self.db.check("fresh",replacement),"BOOKED")
        self.assertTrue(self.current("fresh")["ticket"])

    def test_first_seen_paid_at_cutoff_goes_to_review(self):
        ident=self.book()
        self.clock.t+=180
        self.issuer.reply=paid
        self.assertEqual(self.db.check("me",ident),"REVIEW")
        self.assertIsNone(self.current()["ticket"])

    def test_rpc_unavailable_never_means_unpaid(self):
        ident=self.book()
        self.issuer.reply=unreachable
        self.clock.t+=360
        self.assertEqual(self.db.check("me",ident),"CHECK")
        self.assert_problem("slot_taken",self.book,"next")

    def test_stale_empty_read_cannot_undo_settlement(self):
        ident=self.book()
        began,go=threading.Event(),threading.Event()
        def stale(b):
            began.set()
            go.wait(timeout=4)
            return Observation(b,"Expired")
        self.issuer.reply=stale
        with ThreadPoolExecutor(max_workers=1) as pool:
            run=pool.submit(self.db.check,"me",ident)
            self.assertTrue(began.wait(timeout=3))
            self.issuer.reply=paid
            self.assertEqual(self.db.check("me",ident),"BOOKED")
            go.set()
            self.assertEqual(run.result(timeout=4),"BOOKED")
        self.assertEqual(self.current()["state"],"BOOKED")

    def test_changed_provider_record_requires_review(self):
        self.issuer.reply=broken
        self.assertEqual(self.db.check("me",self.book()),"REVIEW")

    def test_early_expiry_is_inconsistent(self):
        self.issuer.reply=lambda b:Observation(b,"Expired")
        self.assertEqual(self.db.check("me",self.book()),"REVIEW")
        self.assert_problem("slot_taken",self.book,"other")

    def test_no_credit_after_explicit_cancellation(self):
        ident=self.book()
        self.issuer.reply=lambda b:Observation(b,"Cancelled")
        self.assertEqual(self.db.check("me",ident),"CANCELLED")
        self.issuer.reply=paid
        self.assertEqual(self.db.check("me",ident),"REVIEW")
        self.assertIsNone(self.current()["ticket"])

    def test_invoice_not_redisplayed_after_received_then_open(self):
        ident=self.book()
        self.issuer.reply=lambda b:Observation(b,"Received")
        self.assertEqual(self.db.check("me",ident),"RECEIVED")
        self.issuer.reply=unreachable
        self.assertEqual(self.db.check("me",ident),"CHECK")
        self.issuer.reply=lambda b:Observation(b,"Open")
        for _ in range(3):
            self.assertEqual(self.db.check("me",ident),"REVIEW")
            self.assertIsNone(self.current()["invoice"])

    def test_concurrent_paid_reply_after_expiry_is_flagged(self):
        ident=self.book()
        began,go=threading.Event(),threading.Event()
        def delayed(b):
            began.set()
            go.wait(timeout=4)
            return paid(b)
        self.issuer.reply=delayed
        with ThreadPoolExecutor(max_workers=1) as pool:
            run=pool.submit(self.db.check,"me",ident)
            self.assertTrue(began.wait(timeout=2))
            self.clock.t+=180
            self.issuer.reply=lambda b:Observation(b,"Expired")
            self.assertEqual(self.db.check("me",ident),"EXPIRED")
            self.book("replacement")
            go.set()
            self.assertEqual(run.result(timeout=4),"REVIEW")
        self.assertEqual(self.current("replacement")["state"],"OPEN")
        self.assertIsNone(self.current()["ticket"])

    def test_immutable_bill_binding_in_reissue_attempt(self):
        self.issuer.override=lambda b:replace(b,label="unrelated customer")
        self.book()
        self.assertEqual(self.current()["state"],"REVIEW")
        self.assertIsNone(self.current()["invoice"])

    def test_unresolved_invoice_at_slot_start_is_quarantined(self):
        ident=self.book()
        self.issuer.reply=unreachable
        self.clock.t=self.slot
        self.assertEqual(self.db.check("me",ident),"REVIEW")
        self.assertIsNone(self.current()["ticket"])
        with self.db.connection() as con:
            self.assertEqual(self.db._row(con,ident)["active"],1)
        later=self.db.slots(self.clock())[1]
        self.assertNotEqual(self.book("me",later,"7"*32),ident)

    def test_uncertainty_never_blocks_future_bookings_forever(self):
        first=self.book()
        self.issuer.reply=unreachable
        self.clock.t=self.slot+SLOT*5
        later=self.db.slots(self.clock())[1]
        new=self.book("me",later,"6"*32)
        self.assertNotEqual(first,new)
        self.assertEqual(self.current(focus=first)["state"],"REVIEW")
        self.assertEqual(self.current(focus=new)["state"],"OPEN")

    def test_owner_slot_deadline_and_bill_are_immutable(self):
        ident=self.book()
        for column in ("slot","created","deadline","owner","nonce","bill","payment_hash","invoice_key"):
            with self.assertRaises(sqlite3.IntegrityError), self.db.connection(write=True) as con:
                con.execute("UPDATE reservation SET "+column+"=? WHERE id=?",("x",ident))
        self.assertEqual(self.current()["slot"],self.slot)

    def test_quarantined_state_never_auto_issues(self):
        ident=self.book()
        self.issuer.reply=broken
        self.assertEqual(self.db.check("me",ident),"REVIEW")
        self.issuer.reply=paid
        self.assertEqual(self.db.check("me",ident),"REVIEW")
        self.assertIsNone(self.current()["ticket"])

    def test_preflight_and_actual_v1_hash_rejected(self):
        from ledger import HISTORICAL
        for i,h in enumerate(sorted(HISTORICAL)):
            self.issuer.override=lambda bill:replace(bill,payment_hash=h)
            self.book(str(i),slot=self.slot+i*SLOT)
            self.assertEqual(self.current(str(i))["state"],"REVIEW")

    def test_duplicate_encoded_invoice_not_allowed_even_if_claimed_hash_differs(self):
        first=self.book()
        original=self.current()["invoice"]
        self.issuer.override=lambda b:replace(b,encoded=original)
        self.book("other",self.slot+SLOT)
        self.assertEqual(self.current("other")["state"],"REVIEW")
        self.assertEqual(self.current()["id"],first)

    def test_restart_persists_pinned_receiver(self):
        self.db.pin_merchant("C")
        other=Ledger(self.path,self.issuer,clock=self.clock)
        with self.assertRaises(Inconsistent):other.pin_merchant("D")
        other.pin_merchant("C")

    def test_unknown_preexisting_ledger_version_refused(self):
        path=Path(self.home.name)/"old.sqlite"
        con=sqlite3.connect(path)
        con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT)")
        con.commit();con.close()
        with self.assertRaises(ValueError):Ledger(path,self.issuer,clock=self.clock)

    def test_early_issue_from_future_never_displayed(self):
        self.issuer.override=lambda b:replace(b,issued_ms=b.issued_ms+1000)
        self.book()
        self.assertEqual(self.current()["state"],"REVIEW")
        self.assertIsNone(self.current()["invoice"])

    def test_too_old_issue_never_displayed(self):
        self.issuer.override=lambda b:replace(b,issued_ms=b.issued_ms-1000)
        self.book()
        self.assertEqual(self.current()["state"],"REVIEW")
        self.assertIsNone(self.current()["invoice"])

    def test_clock_regression_blocks_spurious_payment(self):
        ident=self.book()
        self.clock.t-=1
        self.issuer.reply=paid
        self.assertEqual(self.db.check("me",ident),"REVIEW")
        self.assertIsNone(self.current()["ticket"])

    def test_received_then_payment_within_hold(self):
        ident=self.book()
        self.issuer.reply=lambda b:Observation(b,"Received")
        self.assertEqual(self.db.check("me",ident),"RECEIVED")
        self.clock.t+=12
        self.issuer.reply=paid
        self.assertEqual(self.db.check("me",ident),"BOOKED")
        self.assertTrue(self.current()["ticket"])

    def test_concurrent_receiver_polls_do_not_issue_twice(self):
        ident=self.book()
        self.issuer.reply=paid
        replies=together(20,lambda _:self.db.check("me",ident))
        self.assertEqual(replies.count(("ok","BOOKED")),20)
        before=self.current()
        self.assertEqual(sum(e["state"]=="BOOKED" for e in before["events"]),1)
        self.db.check("me",ident)
        self.assertEqual(self.current()["ticket"],before["ticket"])

    def test_redeemed_result_survives_retry_and_restart(self):
        ident=self.book()
        self.issuer.reply=paid
        self.db.check("me",ident)
        ticket=self.current()["ticket"]
        self.clock.t=self.slot
        result=together(16,lambda _:self.db.redeem(ticket))
        self.assertEqual(result.count(("ok",self.slot)),1)
        self.assertEqual(result.count(("error","invalid_pass")),15)
        restarted=Ledger(self.path,self.issuer,clock=self.clock)
        self.assertEqual(restarted.check("me",ident),"USED")
        self.assertIsNone(restarted.dashboard("me")["current"]["ticket"])
