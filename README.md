# LayerPass

**One printer slot. One Fiber payment. One check-in.**

Two makers want the same ten minutes on a shared 3D printer. LayerPass holds the slot for the first of them while a Fiber payment clears, then issues a pass the front desk accepts exactly once, during that slot.
On the public Pudge testnet, the lab's node reported **Paid 277 ms** after the payer sent, and the desk refused a replay of the same pass **148 ms** after admitting it.

[Simulator](docs/index.html) · [90-second testnet film](docs/watch.html) · [Run evidence](VERIFICATION.md) · [FAQ](FAQ.md) · [日本語](QUICKSTART-JA.md)

## The ¥50 problem

Ten minutes on a ¥300/hour printer prorates to ¥50. Two minutes of staff time spent matching a payment screenshot to a calendar entry costs the same ¥50, at an assumed ¥1,500/hour. Short slots lose money at the desk, in the reconciliation, long before card fees matter.

LayerPass removes the reconciliation. The lab's own Fiber node issues one invoice per slot and is the only thing the app believes about payment. Staff keep the part that needs a person: checking training and running the machine.

## Try it in a minute

Run this from the directory containing this README. You need Python and a browser. No installation, account or wallet.

~~~sh
python -m http.server 8080 --bind 127.0.0.1 --directory docs
~~~

Open <http://127.0.0.1:8080/>. The browser uses only the files in `docs/`. You can also open `docs/index.html` offline; serve it over HTTP if you want video captions and clipboard support.

1. **Visitor A** → **10:30** → **Hold this slot**. The QR and the copy button carry the same practice text.
2. Switch to **Visitor B**. The slot is taken, and A's invoice is hidden from B.
3. Back to A: **Test an exception → Receiving**. No pass yet. Choose **Simulate Paid**, then **Show the same pass again**.
4. **Simulate check-in at start**, then **Try to reuse the pass**. The second attempt is refused.
5. Reset, hold again and try **Unavailable**. The slot stays held. Only **Simulate issuer expiry** releases it.

The simulator runs two visitors in one tab with a non-payable practice QR, and reloading resets it. The real payment is in the next section.

## What happened on Pudge

One slot, one invoice, one payment, one admission, recorded on 15 December 2026 JST. [Watch the 90-second film](docs/watch.html) or read the [masked run record](evidence/testnet-run.json).

| Time, JST | Observed |
|---|---|
| 02:05:23.320 | Two isolated browser sessions request the 02:10 slot together. A gets the hold (HTTP 200). B gets 409 `slot_taken`. |
| 02:05:24.096 | The lab's node shows a signed invoice, Open: 100,000,000 shannons (1 test CKB), TTL 180 s. |
| 02:05:26.215 | QR image, clipboard text and original invoice have identical SHA-256 digests. |
| 02:05:29.772 | A separate payer submits one payment. |
| 02:05:29.914 | Payer reports Success after 142 ms. Routing fee: 0 shannons. |
| 02:05:30.049 | **The lab's node reports Paid after 277 ms**, same payment hash. |
| 02:05:30.053 | Balances move by exactly 1 test CKB: payer 399 → 398, receiver 101 → 102. |
| 02:06:45.102 | Desk refuses the pass before the slot: `outside_window`. |
| 02:10:00.593 | Desk admits the pass inside its slot. |
| 02:10:00.741 | **Desk refuses the same pass 148 ms later**: `invalid_pass`. |
| 02:10:00.857 | Ledger reads ISSUING → OPEN → BOOKED → USED, with one admission. |

| Identifier | Value |
|---|---|
| Fiber payment hash (off-chain) | `0xeeec6f430acefba8f17f82a148151a81d455e615ba759067de8bf1e22f1d47e8` |
| Channel funding transaction (on-chain) | [`0x9770a589ec162430e8acddc2388215ed881ad3e1d7e771f265d46829294c6b1c`](https://pudge.explorer.nervos.org/transaction/0x9770a589ec162430e8acddc2388215ed881ad3e1d7e771f265d46829294c6b1c), output 0 |
| Funding block | 23,385,644 (`0xe5756d920579e57aa7f088dc6b0de92362dec74fe6e484bbb64f9a1aabb6307c`) |
| Channel capacity | 700 test CKB |
| Fiber node | FNN 0.10.1, payer and receiver as separate processes |
| Run record SHA-256 | `5760fea0ab91de3af0418b3ffa4ebc0d52e4061e9aba1ec15c1f98ab6babfd5a` |

The full timeline (13 observations), the masked captures and the measurement method are in [VERIFICATION.md](VERIFICATION.md).

## How it works

~~~text
Visitor A/B → exclusive SQLite hold → lab's FNN node issues invoice
                                         ↓
Visitor's own Fiber client ── channel ──→ lab's FNN node
                                         ↓ get_invoice
Staff ← single-use pass ← exact Paid match inside the hold
~~~

Two systems, two jobs. **SQLite decides who holds the slot. Fiber decides whether it was paid for.**

1. **Hold.** SQLite grants one exclusive hold. Only then does the lab's node issue an invoice with a 180-second life, bound to one session, one reservation, printer P1 and one UTC slot.
2. **Show.** The app verifies the original Open invoice (amount, network, payee, asset, fingerprint, payment hash, expiry) and renders its exact text locally as a QR and copyable string, visible to the holder's session only.
3. **Pay.** The visitor pays from their own Fiber client. The merchant app has no sender credentials and cannot send funds.
4. **Verify.** The app asks the lab's own node with `get_invoice`. It never accepts a screenshot or a payment status supplied by the client.
5. **Admit.** Staff consume the pass atomically inside its time window. One pass, one admission.

## Fail-closed state machine

~~~text
          hold granted      invoice verified Open     matching Paid in hold     desk check-in in slot
 (free) ───────────► ISSUING ───────────────► OPEN ───────────────────► BOOKED ───────────────► USED
                                               │
                                               └─ issuer confirms expiry or cancellation → slot released
~~~

A pass is issued only on the step into BOOKED. Every uncertain outcome keeps the slot protected instead of guessing.

| The lab's node says | LayerPass does |
|---|---|
| Open | Keeps the hold. |
| Received | Treats it as pending. No pass. |
| Paid, matching, inside the hold | Issues one pass. Asking again returns the same pass. |
| Paid, but late or conflicting | Sends it to operator review. No automatic retry or refund. |
| Nothing (outage), or a stale Open after the local countdown | Keeps the slot held. A timer alone never releases it. |
| Expiry or cancellation, confirmed by the issuer | Releases the slot. |

| At the desk | Result |
|---|---|
| Pass shown before the slot | `NOT ADMITTED: outside_window` |
| First use inside the slot | `ADMITTED`, ledger moves to USED |
| Same pass again | `NOT ADMITTED: invalid_pass` |

## Why Fiber

- **It fits a counter.** A pre-opened channel lets a repeat visitor pay without waiting for a fresh CKB block confirmation on every visit.
- **It fits ¥50.** The direct route in the recorded run charged zero routing fee.
- **The lab verifies its own receipt.** The invoice comes from the lab's node and is checked on the lab's node.
- **No custody.** Payment goes from the visitor's client to the lab's node. LayerPass holds nobody's funds and has no send-payment API.

## Run the application

Python 3.12. No pip packages are required for the app or its unit tests.

| Mode | Start | What runs |
|---|---|---|
| Browser practice | Static command above | Sample QR and two visitor views. No persistence, no Fiber connection. |
| Local sandbox | `python app.py --mode sandbox` | HTTP sessions and SQLite with a simulated receiver |
| Merchant | `python app.py` | SQLite plus a trusted, operator-controlled Pudge FNN receiver |

Open <http://127.0.0.1:8741/> for the last two. Use separate browser profiles to race for a slot in the sandbox. Keep the app, the database and FNN on the operator's machine; the local app is not an internet-facing checkout.

**Merchant setup.** Prepare your own trusted FNN receiver on CKB Pudge with enough inbound capacity. Its local RPC defaults to `127.0.0.1:8237`; change the port with `--receiver-port`. Pin the operator's known compressed public node key with `--merchant-pubkey`, or the first trusted local receiver is pinned to a new database. The app refuses any other node or chain. A separate compatible client handles payment.

**Desk.** Run `python app.py --board` or `python app.py --redeem` in a separate terminal and enter the pass only at the prompt. Match the running server's mode and database: add `--mode sandbox` for practice and repeat any custom `--db`. The desk commands are local and do not contact the node.

## Verify it yourself

~~~sh
python -B -m unittest discover -s tests
python -B qa/verify_trace.py --self-test
~~~

No node, wallet or credentials needed. The trace checker validates the 13 recorded observations, four image digests and QR identity, and its self-test rejects 29 of 29 inconsistent variants.

| Suite | Passed | What it exercises |
|---|---:|---|
| SQLite ledger | 63 | Exclusive holds, deadlines, persistence, one-use admission |
| Merchant adapter | 30 | FNN metadata, status interpretation, transport failures |
| Customer session and desk | 28 | Session isolation, QR access, polling, CLI behavior |
| Loopback integration | 19 | Local HTTP with a simulated receiver |
| **Automated tests** | **140** | Sum of the four rows above |
| Browser: merchant | 54 | Local app, simulated receiver, QR and clipboard equality |
| Browser: sandbox | 51 | Separate sessions, conflicts, one-use check-in |
| Browser: public interface and film | 141 | Static site, offline walkthrough, playback, caption alignment |
| QR cross-check | 96 | Practice QR matrices against the bundled Python reference |

Browser checks are optional and described in [VERIFICATION.md](VERIFICATION.md).

## Scope

What the evidence covers, stated once:

- **Network.** Public CKB testnet (Pudge) and test CKB. No mainnet assets.
- **Nodes.** Two FNN 0.10.1 processes on one host, both operated for the test. The payer was separate from LayerPass. It was not a third-party wallet.
- **Timing.** 277 ms runs from the payer's RPC submission to the lab node's first observed Paid, on one direct pre-funded channel. Channel funding, routing setup, wallet onboarding and screen time are outside that figure, and other routes can take longer or charge fees.
- **On-chain versus off-chain.** The funding transaction shows the channel exists on-chain. The payment is off-chain; its evidence is the recorded run, which the offline checker tests for internal consistency.
- **Hardware.** The pass admits a person at a staffed desk. LayerPass sends no command to any machine.
- **Demand.** No customers yet. The automated tests make no live payments.

## Beyond the printer

The ten-minute printer slot comes first because that is where billing by hand hurts most. The same hold, pay and single-use pass flow suits any short rental at a staffed desk. The simulator's **Laser & booths** tab previews 15–30 minute blocks for laser setup, photography and recording booths. **Kiosk / GPU** sketches a possible later direction. Both tabs are previews and take no reservations or payments.

## Hosting, license, credits

For static hosting, publish only the contents of `docs/` at one site root, then check `index.html` and `watch.html` while signed out. If the source must stay judge-only, keep this repository private and use a separate static-only repository.

Original code: [MIT](LICENSE). See [notices](NOTICE.md) for vendor and media terms. AI assisted development, tests, research, writing and video preparation.
