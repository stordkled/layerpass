"""Local customer entry point and operator admission tests. No outside requests."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import contextlib
import http.client
import io
import json
import os
import tempfile
import threading
import unittest

import app
from ledger import Ledger, TEST_HASH, SLOT
from tests.test_ledger import Clock, IssuerFixture, paid


class Session:
    def __init__(self,server):
        self.port=server.server_port
        self.cookie=''

    def request(self,path,post=None,override=None):
        client=http.client.HTTPConnection("127.0.0.1",self.port,timeout=8)
        headers={"Origin":f"http://127.0.0.1:{self.port}","X-LayerPass":"local-v2",
                 "Content-Type":"application/json","Cookie":self.cookie,**(override or {})}
        raw=post if isinstance(post,bytes) else json.dumps(post)
        client.request("GET" if post is None else "POST",path,body=None if post is None else raw,headers=headers)
        try:
            response=client.getresponse()
            if response.getheader("Set-Cookie"):
                self.cookie=response.getheader("Set-Cookie").split(";")[0]
            body=response.read()
            if response.getheader("Content-Type","").startswith("application/json"):
                body=json.loads(body)
            return response.status,body,dict(response.getheaders())
        finally:
            client.close()

    def get(self):
        return self.request("/api/state")[1]

    def take(self,slot,nonce='d'*32):
        return self.request("/api/reserve",{"slot":slot,"nonce":nonce})

    def act(self,ident,action):
        return self.request("/api/demo",{"ref":ident,"action":action})


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        db=Ledger(Path(cls.temp.name)/"starter.sqlite")
        cls.server=app.LocalApp(db,0)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.temp.cleanup()

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock=Clock()
        self.db=Ledger(Path(self.tmp.name)/"state.sqlite",clock=self.clock)
        self.server.ledger=self.db
        self.user=Session(self.server)
        self.slot=self.user.get()["slots"][1]["start"]

    def test_assets_readable_no_unintended_state(self):
        for name in app.FILES:
            status,_,hdr=self.user.request(name)
            self.assertEqual(status,200)
            self.assertEqual(hdr['Cache-Control'],'no-store')
            self.assertIn("connect-src 'self'",hdr['Content-Security-Policy'])
        self.assertIsNone(self.user.get()["current"])

    def test_session_cookie_is_opaque_local(self):
        user=Session(self.server)
        status,state,hdr=user.request("/api/state")
        self.assertEqual(status,200)
        self.assertIn("HttpOnly",hdr["Set-Cookie"])
        self.assertIn("SameSite=Strict",hdr["Set-Cookie"])
        self.assertNotIn(user.cookie.split("=")[1],json.dumps(state))

    def test_wrong_host_or_origin_rejected(self):
        for modified in ({"Host":"example.invalid"},{"Origin":"https://example.invalid"},{"Sec-Fetch-Site":"cross-site"}):
            self.assertEqual(self.user.request('/api/state',override=modified)[0],403)

    def test_missing_browser_session_does_not_book(self):
        self.assertEqual(Session(self.server).take(self.slot)[0],403)
        self.assertIsNone(self.user.get()["current"])

    def test_unknown_parameters_cannot_set_price_or_confirm(self):
        for extra in ({"amount":0},{"state":"BOOKED"},{"payment_hash":TEST_HASH},{"currency":"Fibb"}):
            req={"slot":self.slot,"nonce":"0"*32,**extra}
            self.assertEqual(self.user.request("/api/reserve",req)[0],400)
        self.assertIsNone(self.user.get()["current"])

    def test_reject_malformed_json_or_wrong_content_type(self):
        for data in (b"{", b"{}", b'{"slot":1,"slot":1}', b'[]',b'a'*2500):
            self.assertEqual(self.user.request('/api/reserve',data)[0],400)
        self.assertEqual(self.user.request('/api/reserve',{},{"Content-Type":"text/plain"})[0],400)
        self.assertEqual(self.user.request('/api/reserve',{},{"X-LayerPass":"wrong"})[0],400)

    def test_only_known_endpoints(self):
        for path in ("/.local/state.sqlite","/app.py","/qa","/api/reserve","/api/payment"):
            self.assertEqual(self.user.request(path)[0],404)
        self.assertEqual(self.user.request('/api/send',{})[0],404)

    def test_competing_http_users(self):
        users=[Session(self.server) for _ in range(8)]
        for item in users:item.get()
        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses=list(pool.map(lambda item:item.take(self.slot)[0],users))
        self.assertEqual(statuses.count(200),1)
        self.assertEqual(statuses.count(409),7)

    def test_reload_after_paid(self):
        _,data,_=self.user.take(self.slot)
        ref=data["current"]["id"]
        self.assertEqual(self.user.act(ref,"pay")[0],200)
        second=Session(self.server);second.cookie=self.user.cookie
        first=self.user.get()["current"]
        self.assertEqual(second.get()["current"]["ticket"],first["ticket"])
        self.assertEqual(second.take(self.slot)[1]["current"]["id"],ref)
        self.assertEqual(len(second.get()["recent"]),1)

    def test_another_browser_cannot_view_pass(self):
        other=Session(self.server);other.get()
        ref=self.user.take(self.slot)[1]["current"]["id"]
        permit=self.user.act(ref,"pay")[1]["current"]["ticket"]
        self.assertNotIn(permit,json.dumps(other.get()))
        self.assertNotIn(ref,json.dumps(other.get()))
        self.assertEqual(other.request("/api/state?ref="+ref)[0],404)
        self.assertEqual(other.request("/api/check",{"ref":ref})[0],404)
        self.assertEqual(other.act(ref,"expire")[0],404)

    def test_invalid_history_ref(self):
        for query in ("ref=missing","typo=0","ref=x&ref=y"):
            self.assertEqual(self.user.request("/api/state?"+query)[0],400)

    def test_testnet_guard_and_no_scenario_actions(self):
        p=IssuerFixture()
        self.server.ledger=Ledger(Path(self.tmp.name)/"testnet.sqlite",p,clock=self.clock)
        _,data,_=self.user.take(self.slot)
        self.assertEqual(data["mode"],"merchant")
        ref=data["current"]["id"]
        self.assertTrue(data["current"]["invoice"])
        self.assertEqual(self.user.act(ref,"pay")[0],404)
        self.assertEqual(self.user.request("/api/check",{"ref":ref,"paid":True})[0],400)
        self.assertFalse(self.user.get()["current"]["ticket"])
        p.reply=paid
        current=self.user.request("/api/check",{"ref":ref})[1]["current"]
        self.assertTrue(current["ticket"])
        self.assertIsNone(current["invoice"])
        self.assertTrue(current["payment_hash"])

    def test_no_automatic_payment_action_on_get(self):
        ref=self.user.take(self.slot)[1]["current"]["id"]
        for _ in range(4):
            self.assertEqual(self.user.get()["current"]["state"],"OPEN")
        self.assertEqual(self.user.request("/api/check",{"ref":ref})[1]["current"]["state"],"OPEN")
        with self.db.connection() as con:
            self.assertEqual(con.execute("SELECT simulated_settlements FROM sandbox_node").fetchone()[0],0)

    def test_external_preflight_never_an_unlock(self):
        proof=self.user.request("/field-check.json")[1]
        self.assertEqual(proof["payment_hash"],TEST_HASH)
        self.assertNotEqual(proof["sender"]["testnet_address"],proof["receiver"]["testnet_address"])
        self.assertEqual(proof["sender"]["payment_status"],"Success")
        self.assertEqual(proof["receiver"]["invoice_status"],"Paid")
        self.assertEqual(self.user.request("/api/check",proof)[0],400)
        self.assertIsNone(self.user.get()["current"])

    def test_expiry_releases_for_same_or_new_customer(self):
        a=self.user.take(self.slot)[1]["current"]
        self.clock.t=a["deadline"]
        self.assertEqual(self.user.request("/api/check",{"ref":a["id"]})[1]["current"]["state"],"EXPIRED")
        other=Session(self.server)
        other.get()
        self.assertEqual(other.take(self.slot)[0],200)

    def test_cli_one_use(self):
        ref=self.user.take(self.slot)[1]["current"]["id"]
        ticket=self.user.act(ref,"pay")[1]["current"]["ticket"]
        old=os.umask(0o077)
        try:
            with patch('builtins.input',return_value=ticket), patch.object(app,'Ledger',return_value=self.db), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(app.main(["--redeem"]),1)
                self.clock.t=self.slot
                self.assertEqual(app.main(["--redeem"]),0)
                self.assertEqual(app.main(["--redeem"]),1)
        finally:
            os.umask(old)
        self.assertEqual(self.user.get()["current"]["state"],"USED")

    def test_no_fallthrough_on_node_failure(self):
        old=os.umask(0o077)
        try:
            with patch.object(app.Merchant,"identify",side_effect=app.Unavailable("not running")), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(app.main(["--mode","merchant","--db",str(Path(self.tmp.name)/"bad.sqlite")]),2)
            self.assertFalse((Path(self.tmp.name)/"bad.sqlite").exists())
        finally:
            os.umask(old)

    def attach_issuer(self):
        self.issuer=IssuerFixture()
        self.db=Ledger(Path(self.tmp.name)/"invoices.sqlite",self.issuer,clock=self.clock)
        self.server.ledger=self.db

    def test_closed_tab_does_not_miss_timely_confirmation(self):
        self.attach_issuer()
        act=self.user.take(self.slot)[1]["current"]
        self.issuer.reply=paid
        self.clock.t=act["deadline"]-10
        self.server.reconcile_once()
        self.clock.t+=50
        seen=self.user.get()["current"]
        self.assertEqual((seen["state"],seen["id"]),("BOOKED",act["id"]))
        self.assertTrue(seen["ticket"])
        with patch.object(self.issuer,"observe",side_effect=AssertionError("terminal read")):
            self.server.reconcile_once()
            self.assertEqual(self.user.get()["current"]["ticket"],seen["ticket"])

    def test_offline_is_not_unpaid_after_closed_tab(self):
        self.attach_issuer()
        act=self.user.take(self.slot)[1]["current"]
        self.clock.t=act["deadline"]+1
        with patch.object(self.issuer,"observe",side_effect=app.Unavailable("offline")):
            self.server.reconcile_once()
        self.assertEqual(self.user.get()["current"]["state"],"CHECK")
        other=Session(self.server)
        other.get()
        self.assertEqual(other.take(self.slot)[0],409)
        self.issuer.reply=paid
        self.server.reconcile_once()
        self.assertEqual(self.user.get()["current"]["state"],"REVIEW")
        self.assertFalse(self.user.get()["current"]["ticket"])

    def test_closed_tab_can_expire_without_new_request(self):
        from fiber import Observation
        self.attach_issuer()
        a=self.user.take(self.slot)[1]["current"]
        self.clock.t=a["deadline"]+1
        self.issuer.reply=lambda b:Observation(b,"Expired")
        self.server.reconcile_once()
        self.assertEqual(self.user.get()["current"]["state"],"EXPIRED")
        self.assertTrue(any(s["start"]==self.slot and s["status"]=="free" for s in self.user.get()["slots"]))

    def test_stopped_sweep_does_not_access_provider(self):
        self.attach_issuer()
        self.user.take(self.slot)
        stop=threading.Event()
        stop.set()
        with patch.object(self.issuer,"observe",side_effect=AssertionError("post-stop call")):
            self.server.reconcile_once(stop)
            self.server.sweep(stop)
        self.assertEqual(self.user.get()["current"]["state"],"OPEN")

    def test_board_excludes_pass_invoice_hash_and_browser_reference(self):
        self.attach_issuer()
        a=self.user.take(self.slot)[1]["current"]
        self.issuer.reply=paid
        self.server.reconcile_once()
        b=self.user.get()["current"]
        buf=io.StringIO()
        prev=os.umask(0o077)
        try:
            with patch.object(app,"Ledger",return_value=self.db),contextlib.redirect_stdout(buf),patch.object(app.Merchant,"identify",side_effect=AssertionError("operator used network")):
                self.assertEqual(app.main(["--mode","merchant","--board"]),0)
        finally:
            os.umask(prev)
        screen=buf.getvalue()
        self.assertIn(a["id"][-8:],screen)
        self.assertIn("BOOKED",screen)
        self.assertIn("JST",screen)
        for private in (a["id"],a["payment_hash"],a["invoice"],b["ticket"],self.user.cookie):
            self.assertNotIn(private,screen)

    def test_empty_board_has_no_side_effects(self):
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf):
            app.print_board(self.db)
        self.assertIn("No current reservations",buf.getvalue())
        self.assertEqual(self.user.get()["recent"],[])

    def test_qr_is_owner_only_and_disappears_on_payment(self):
        self.attach_issuer()
        a=self.user.take(self.slot)[1]["current"]
        dest="/api/invoice-qr?ref="+a["id"]
        code,png,h=self.user.request(dest)
        self.assertEqual((code, h["Content-Type"], h["Cache-Control"]), (200, "image/png", "no-store"))
        self.assertTrue(png.startswith(b"\x89PNG"))
        other=Session(self.server);other.get()
        self.assertEqual(other.request(dest)[0],404)
        self.issuer.reply=paid
        self.server.reconcile_once()
        self.assertEqual(self.user.request(dest)[0],404)

    def test_qr_not_available_after_hold_even_offline(self):
        self.attach_issuer()
        a=self.user.take(self.slot)[1]["current"]
        self.clock.t=a["deadline"]
        self.assertEqual(self.user.request("/api/invoice-qr?ref="+a["id"])[0],404)
        self.assertIsNone(self.user.get()["current"]["invoice"])

    def test_qr_does_not_accept_foreign_invoice(self):
        self.assertEqual(self.user.request("/api/invoice-qr?invoice=forged")[0],400)
        self.assertEqual(self.user.request("/api/invoice-qr")[0],400)
        self.assertEqual(self.user.request("/api/invoice-qr",{"invoice":"fake"})[0],404)

    def test_late_paid_reaches_operator_without_original_tab(self):
        from fiber import Observation
        self.attach_issuer()
        a=self.user.take(self.slot)[1]["current"]
        self.issuer.reply=lambda b:Observation(b,"Cancelled")
        self.server.reconcile_once()
        self.assertEqual(self.user.get()["current"]["state"],"CANCELLED")
        self.issuer.reply=paid
        self.server.reconcile_once()
        self.assertEqual(self.user.get()["current"]["state"],"REVIEW")
        self.assertIsNone(self.user.get()["current"]["ticket"])

    def test_no_callback_or_forged_payment_fields(self):
        self.attach_issuer()
        a=self.user.take(self.slot)[1]["current"]
        for path in ("/api/confirm","/api/webhook","/api/pay","/api/settle","/api/payment"):
            self.assertEqual(self.user.request(path,{"ref":a["id"],"status":"Paid"})[0],404)
        for field in ("amount","invoice","invoice_address","status","slot","hash","paid_at","signature"):
            self.assertEqual(self.user.request("/api/check",{"ref":a["id"],field:"Paid"})[0],400)
        self.assertIsNone(self.user.get()["current"]["ticket"])
