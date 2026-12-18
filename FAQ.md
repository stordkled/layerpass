# LayerPass | Questions a judge would ask

**Did a real Fiber payment happen, or is this a mock-up?**  
A real one, on the public Pudge testnet on 15 December 2026 JST. The lab's node issued an invoice for 1 test CKB, a separate FNN 0.10.1 payer paid it once over a direct channel, and the lab's node reported Paid. The payment hash is `0xeeec6f430acefba8f17f82a148151a81d455e615ba759067de8bf1e22f1d47e8`. The channel's funding transaction is in [Pudge block 23,385,644](https://pudge.explorer.nervos.org/transaction/0x9770a589ec162430e8acddc2388215ed881ad3e1d7e771f265d46829294c6b1c). The [90-second film](docs/watch.html) and the [run record](VERIFICATION.md) show every step.

**What exactly does "277 ms" measure?**  
The time from the payer's RPC submission to the lab node's first observed Paid, on one direct, pre-funded channel. The payer's own node reported Success at 142 ms. Wallet taps, QR scanning and screen rendering are outside that figure, and a routed path can take longer. For the desk the practical point is that payment finished well inside the 180-second hold.

**And "148 ms"?**  
The gap between two desk attempts with the same pass. The desk admitted it at 02:10:00.593 JST. The same code was tried again and refused at 02:10:00.741 with `invalid_pass`. Check-in is one atomic ledger write, so a fast replay loses the same way a slow one does.

**Why Fiber? A card terminal already exists.**  
Because of the size of the sale. Ten minutes on a ¥300/hour printer is ¥50, which is also Stripe's minimum charge amount in yen. With a funded channel a regular pays inside the hold without waiting for a new CKB block on each visit, and the direct route in our run charged zero routing fee. Just as important, the invoice is issued and checked on the lab's own node, so staff stop reconciling receipts against bookings by hand.

**What does Fiber do here, and what does SQLite do?**  
SQLite decides who holds the slot, and that is what prevents double booking. Fiber decides whether the slot was paid for. The hold is granted first and the invoice second, so whoever loses the race is told before paying anything. In the recorded run, visitor B got HTTP 409 `slot_taken` at that point.

**A visitor shows a screenshot that says "paid". Now what?**  
It doesn't count. The app issues a pass only when the lab's own node reports a matching Paid inside the hold: same payment hash, amount, asset, recipient, reservation, slot and expiry. Nothing the customer's device says is an input.

**Someone copies the pass.**  
The pass is a bearer code, so a copy looks identical. The ledger admits it once, inside its slot, and refuses every later attempt. Staff check identity and training in person, the way they do now.

**The payment is stuck, late, or the node is down.**  
The slot stays protected. Received counts as pending and issues no pass. An outage or a stale Open response does not release the slot, and neither does a local countdown. The slot reopens only when the issuer confirms expiry or cancellation. Late or conflicting payments go to an operator for review; the app never retries, refunds or admits automatically. For the visitor the rule is simple: don't pay twice.

**Does LayerPass hold customer funds?**  
No. The visitor pays from their own Fiber client to the lab's node. The merchant app has no sender credentials and no send-payment API.

**Does it work with any Fiber wallet?**  
The recorded run used an FNN 0.10.1 payer that we operated. Other wallets are untested so far. A payment from an independently operated wallet is the next item on the roadmap, ahead of a desk pilot.

**Is every payment free and that fast?**  
The zero fee and the 277 ms describe one direct channel. Routed paths can charge. In a separate preflight using the official Fiber docs' multi-hop testnet walkthrough (A → B → C, 14 December, not run through LayerPass), the fee was 500,000 shannons on a 100,000,000-shannon payment, or 0.5%. Channel funding, closing, inbound liquidity and node operation are costs the lab's subscription has to cover.

**What is simulated in the hosted demo?**  
All of it. The browser demo plays two visitors in one tab with a practice QR whose text begins `PRACTICE NON-PAYABLE`, and the copy button returns exactly that text. It teaches the rules: hold, pending, Paid, one check-in, issuer-confirmed release. For real HTTP sessions and a persistent ledger without a payment, run the local sandbox. For a real payment, watch the film or run merchant mode against your own Pudge node.

**Can the pass start the machine?**  
No, by design. The pass admits a person at a staffed desk, and staff run the printer. LayerPass sends no hardware commands.

**What about laser cutters and booths?**  
The supervised ten-minute printer check-in is the one built end to end. The laser, photography and recording-booth cards preview the same flow in 15–30 minute blocks at the same desk. Kiosks and GPU jobs are ideas for later.

**The market numbers are small. Why?**  
They are bottom-up from a list you can open: 22 sites in the FabLab Japan Network directory, seven in Kanto, at ¥1,000 per site per month. That gives ¥264,000 a year across the directory, ¥84,000 for Kanto, and a year-one target of two sites. We would rather show a beachhead that can be checked line by line than a large number that can't.

**How do I check your evidence without running a node?**  
Two commands, no network:

~~~sh
python -B -m unittest discover -s tests
python -B qa/verify_trace.py --self-test
~~~

The first runs the 140 automated tests. The second validates the 13 recorded observations and four image digests, then rejects 29 of 29 inconsistent variants. This tests the record's internal consistency. The on-chain funding transaction can be confirmed on the Pudge explorer; the off-chain payment itself is documented by the recorded run.

**What has to happen before this takes real money?**  
Staff authentication, recovery and refund procedures, a payment from an independently operated wallet, and local review of payment, tax, privacy and consumer obligations. Then a pilot at one desk, timed against the lab's current checkout.

**How was AI used?**  
AI assisted implementation, testing, research, writing and video preparation.
