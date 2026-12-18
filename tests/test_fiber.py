"""Protocol boundary tests. All payloads below are synthetic data, not signed evidence."""
from copy import deepcopy
import http.client
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fiber import (
    ALLOWED, PRICE, PUDGE, LocalNode, Merchant, Inconsistent, Unavailable, 
    fibt_checksum, label_for, uint, node_key,
)


from tests.receiver_fixture import form_text, example, KEY


class Wire:
    """Mock a single receiver in memory, including the initial Open read."""
    def __init__(self):
        self.key, self.genesis = KEY, PUDGE
        self.now, self.ref = 1797258000, "7"*24
        self.slot = self.now + 600
        self.call_log = []
        self.data = example(label_for(self.ref, self.slot), self.now * 1000)
        self.text = self.data["invoice_address"]
        self.status = "Open"
        self.receiver = Merchant()
        self.receiver.receiver.call = self.answer
        self.parse = lambda d: d

    def answer(self, method, params=None):
        self.call_log.append((method,params))
        if method == "node_info":
            return {"pubkey":self.key, "chain_hash":self.genesis}
        if method == "new_invoice":
            return deepcopy(self.data)
        if method == "parse_invoice":
            return {"invoice":self.parse(deepcopy(self.data["invoice"]))}
        if method == "get_invoice":
            return {**deepcopy(self.data),"status":self.status}
        raise AssertionError("no payer or payment API")

    def issue(self):
        return self.receiver.issue(self.ref,self.slot,self.now,180)


class Adapter(unittest.TestCase):
    def setUp(self):
        self.w=Wire()

    def test_canonical_exact_units_only(self):
        self.assertEqual(uint("0x5f5e100"),100000000)
        for bad in [1, 1.0, True, "0x100000000000000000000000000000000", "0x01","010", "0X1","-0x1","0xf.f"]:
            with self.assertRaises(Inconsistent): uint(bad)

    def test_local_merchant_only(self):
        for p in (-1,100,0,65536,True,"8080","192.0.2.1",None):
            with self.assertRaises(ValueError): LocalNode(p)
        with self.assertRaises(Inconsistent): Merchant(expected_key="not a pubkey")

    def test_no_send_rpc(self):
        self.assertEqual(ALLOWED,{'node_info','get_invoice','new_invoice','parse_invoice'})
        for method in ('get_payment','send_payment','send_transaction','open_channel','keysend','settle_invoice','cancel_invoice'):
            with self.assertRaises(ValueError): LocalNode(8227).call(method)

    def test_checksum_catches_wrong_network_amount_and_damage(self):
        text=self.w.text
        self.assertTrue(fibt_checksum(text))
        for other in (text.upper(),text.replace("fibt","fibb"),text.replace("fibt","fibd"),
                      text.replace("100000000","200000000"),text[:-1],text+"q",None,"fibt","Q"*9000):
            self.assertFalse(fibt_checksum(other))

    def test_minimal_outbound_payload(self):
        bill=self.w.issue()
        self.assertEqual(self.w.call_log, [
            ("node_info", None),
            ("new_invoice",{"currency":"Fibt","amount":"0x5f5e100",
                            "description":bill.label,"expiry":"0xb4","allow_mpp":False}),
            ("parse_invoice",{"invoice":bill.encoded}),
            ("get_invoice",{"payment_hash":bill.payment_hash})])
        self.assertEqual(bill.expires,self.w.now+180)

    def test_initial_peer_pin_rejects_wrong_key(self):
        self.w.receiver.expected = "02" + "1" * 64
        with self.assertRaises(Inconsistent): self.w.issue()
        self.assertEqual(self.w.call_log,[("node_info",None)])

    def test_testnet_genesis_pinned(self):
        self.w.genesis = "0x"+"0"*64
        with self.assertRaises(Inconsistent): self.w.issue()
        self.assertNotIn("new_invoice",[m for m,_ in self.w.call_log])

    def test_bad_signature_metadata(self):
        for bad in (None,"a"*200,"x"*208):
            self.w.data["invoice"]["signature"]=bad
            with self.assertRaises(Inconsistent): self.w.issue()

    def test_wrong_network_amount_and_denomination(self):
        for k,val in (("currency","Fibb"),("currency","Fibd"),("amount",hex(PRICE+1)),("amount",None)):
            w=Wire()
            w.data["invoice"][k]=val
            with self.assertRaises(Inconsistent):w.issue()
        for k in ("udt_script","udt_type_script"):
            w=Wire()
            w.data["invoice"]["data"]["attrs"].append({k:"0x00"})
            with self.assertRaises(Inconsistent):w.issue()

    def test_mismatched_labels_expiry_and_recipient(self):
        for i,pair in enumerate(({"payee_public_key":"02"+"b"*64},{"description":"another slot"},{"expiry_time":"0xb5"})):
            w=Wire()
            w.data["invoice"]["data"]["attrs"][i]=pair
            with self.assertRaises(Inconsistent):w.issue()

    def test_ambiguous_or_null_attributes(self):
        for attr in ({"description":"another"},None,{},{"a":0,"b":0}):
            w=Wire()
            w.data["invoice"]["data"]["attrs"].append(attr)
            with self.assertRaises(Inconsistent):w.issue()

    def test_clock_drift_blocks_long_payment_window(self):
        self.w.data["invoice"]["data"]["timestamp"]=hex((self.w.now+16)*1000)
        with self.assertRaises(Inconsistent):self.w.issue()

    def test_merchant_parse_disagrees(self):
        def shifted(invoice):
            invoice["data"]["payment_hash"]="0x"+"b"*64
            return invoice
        self.w.parse=shifted
        with self.assertRaises(Inconsistent):self.w.issue()

    def test_empty_and_malformed_hash(self):
        for h in (None,123,"0x1","0x"+"b"*62):
            self.w.data["invoice"]["data"]["payment_hash"]=h
            with self.assertRaises(Inconsistent):self.w.issue()

    def test_node_identity_pinned_after_issue(self):
        b=self.w.issue()
        self.w.key="02"+"4"*64
        with self.assertRaises(Inconsistent):self.w.receiver.observe(b)

    def test_counterfeit_readback(self):
        b=self.w.issue()
        self.w.data["invoice"]["amount"]=hex(PRICE-1)
        with self.assertRaises(Inconsistent):self.w.receiver.observe(b)

    def test_only_open_can_be_issued(self):
        for status in ("Paid","Cancelled","Received","Expired","Unknown"):
            w=Wire();w.status=status
            with self.assertRaises(Inconsistent):w.issue()

    def test_no_sender_fee_in_observation(self):
        b=self.w.issue()
        self.w.status="Paid"
        seen=self.w.receiver.observe(b)
        self.assertEqual(seen.invoice_status,"Paid")
        self.assertEqual(set(vars(seen)),{"bill","invoice_status"})
        self.assertNotIn("get_payment",[m for m,_ in self.w.call_log])

    def test_strict_status_case_and_value(self):
        b=self.w.issue()
        for status in (True,"paid","Success",None,"settled",[]):
            self.w.status=status
            with self.assertRaises(Inconsistent):self.w.receiver.observe(b)

    def test_same_payload_changed_signature_denied(self):
        b=self.w.issue()
        self.w.data["invoice"]["signature"]="b"*208
        with self.assertRaises(Inconsistent):self.w.receiver.observe(b)

    def test_added_attribute_rejected_even_at_same_price(self):
        b=self.w.issue()
        self.w.data["invoice"]["data"]["attrs"].append({"new_option":"changed"})
        with self.assertRaises(Inconsistent):self.w.receiver.observe(b)

    def test_changed_encoded_text_rejected(self):
        b=self.w.issue()
        self.w.data["invoice_address"]=form_text("other")
        with self.assertRaises(Inconsistent):self.w.receiver.observe(b)

    def test_readback_must_quote_exact_hash(self):
        b=self.w.issue()
        self.w.status="Paid"
        self.w.receiver.observe(b)
        self.assertEqual(self.w.call_log[-1],("get_invoice",{"payment_hash":b.payment_hash}))

    def test_stale_creation_timestamp(self):
        self.w.data["invoice"]["data"]["timestamp"]=hex((self.w.now-1)*1000)
        with self.assertRaises(Inconsistent):self.w.issue()


class JSONHandler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        status,body=self.server.answer(req)
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body if isinstance(body,bytes) else json.dumps(body).encode())


class RPCTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),JSONHandler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.node=LocalNode(cls.server.server_port)
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(1)

    def test_real_loopback_transport(self):
        self.server.answer=lambda r:(200,{"jsonrpc":"2.0","id":r["id"],"result":{"hello":"world"}})
        self.assertEqual(self.node.call("node_info"),{"hello":"world"})

    def test_reject_malformed_unmatched_or_redirect(self):
        for reply in [(302,b""),(503,b"no"),(200,b"not json"),(200,b"a"*265000),
                      (200,{"jsonrpc":"2.0","id":0,"result":{}}),(200,[])]:
            self.server.answer=lambda r:(reply)
            with self.assertRaises(Unavailable): self.node.call("node_info")

    def test_error_never_leaks_raw_payload(self):
        self.server.answer=lambda r:(200,{"jsonrpc":"2.0","id":r["id"],"error":{"message":"not for UI"}})
        with self.assertRaises(Unavailable) as cm:self.node.call("node_info")
        self.assertNotIn("not for UI",str(cm.exception))

    def test_ambiguous_result_is_not_evidence(self):
        self.server.answer=lambda r:(200,{"jsonrpc":"2.0","id":r["id"],"result":{},"error":None})
        with self.assertRaises(Unavailable):self.node.call("get_invoice",{})

    def test_duplicate_status_in_json_rejected(self):
        self.server.answer=lambda r:(200,('{"jsonrpc":"2.0","id":"%s","result":'
                                         '{"status":"Open","status":"Paid"}}'%r["id"]).encode())
        with self.assertRaises(Unavailable):self.node.call("get_invoice",{})

    def test_non_finite_number_rejected(self):
        self.server.answer=lambda r:(200,{"jsonrpc":"2.0","id":r["id"],"result":{"n":float("nan")}})
        with self.assertRaises(Unavailable):self.node.call("node_info")
