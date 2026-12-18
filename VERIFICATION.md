# LayerPass | Verification

## One slot on the public Pudge testnet

**15 December 2026 JST.** Two isolated Chromium sessions requested P1 for
02:10–02:20. One merchant application and one separate payer used two FNN
0.10.1 processes on a single test host. Both endpoints were under test
control. The payer was external to LayerPass, not an independently operated
third-party wallet. No physical printer or mainnet assets were involved.

- [Sanitized run record](evidence/testnet-run.json): 13 observations; SHA-256
  `5760fea0ab91de3af0418b3ffa4ebc0d52e4061e9aba1ec15c1f98ab6babfd5a`.
- Masked captures: [competing holds](evidence/native-contest.png) ·
  [Open](evidence/native-open.png) · [Booked](evidence/native-booked.png) ·
  [operator check-in and reuse attempt](evidence/native-used.png).
- **Off-chain Fiber payment hash**:
  `0xeeec6f430acefba8f17f82a148151a81d455e615ba759067de8bf1e22f1d47e8`.
- **On-chain channel funding**: [Pudge block 23,385,644, output 0](https://pudge.explorer.nervos.org/transaction/0x9770a589ec162430e8acddc2388215ed881ad3e1d7e771f265d46829294c6b1c).
  The 700 test CKB capacity is not the spendable balance or the invoice amount.
  A public funding record cannot establish that an off-chain invoice was paid.

| Time, JST | Observed result |
|---|---|
| 02:05:18.744 | Existing direct channel ready. Available test balances: payer 399, receiver 101. |
| 02:05:23.320 | Concurrent booking requests: A held the slot (HTTP 200), B got 409 `slot_taken`. |
| 02:05:24.096 | Verified Open, signed Fibt invoice: 100,000,000 shannons, TTL 180 seconds. |
| 02:05:26.215 | ZXing-decoded QR PNG, copied text and original invoice had identical SHA-256 digests. |
| 02:05:29.772 | After a non-settling route check, the separate payer submitted **one** payment. |
| 02:05:29.778 | RPC acknowledged the request, not proof of payment. |
| 02:05:29.914 | Payer Success observed after 142 ms; 0 shannons routing fee for this route. |
| 02:05:30.049 | Receiver Paid observed after 277 ms for the same payment hash. |
| 02:05:30.053 | Available test CKB: payer 398, receiver 102. The ledger recorded one BOOKED transition at 02:05:30, with one-second precision. |
| 02:06:45.102 | The desk rejected the original pass before the slot: `outside_window`. |
| 02:10:00.593 | The operator CLI admitted that pass within its slot. |
| 02:10:00.741 | The CLI rejected the same code 148 ms later: `invalid_pass`. |
| 02:10:00.856–857 | Operator board, then ledger check: ISSUING → OPEN → BOOKED → USED, with one admission. |

The two latency values measure the observer’s first poll of each status after
the payer RPC request. They exclude funding, routing setup, wallet onboarding
and the browser’s display time. The merchant used the receiver status alone.
The payer result was recorded separately for the audit. Other paths can need
more capacity or charge fees.

The captures and structured record document observed behavior. The offline
checker tests internal consistency, not independent or cryptographic proof
of an off-chain settlement. Images omit the usable QR, invoice and pass.
The desk capture contains CLI results, not a second customer visit.
The local app’s [tutorial preflight](evidence/field-check.json) is separate and
never authorizes a booking.

## Reproduce the checks, without sending anything

Use Python 3.12 from the repository root.

~~~sh
python -B -m unittest discover -s tests
python -B qa/verify_trace.py --self-test
~~~

The trace checker validates the 13 observations, four image digests and QR
identity. The self-test rejected **29/29** inconsistent variants. No node,
wallet, credentials or original invoice are required.

| Suite | Passed | What it exercises |
|---|---:|---|
| SQLite ledger | 63 | Exclusive holds, deadlines, persistence and one-use admission |
| Merchant adapter | 30 | FNN metadata, status interpretation and transport failures |
| Customer session and desk | 28 | Session isolation, QR access, polling and CLI behavior |
| Loopback integration | 19 | Local HTTP with a simulated receiver |
| **Automated tests** | **140** | Sum of the four rows above. No live payments. |
| Browser: merchant | 54 | Local shipping app, simulated receiver, QR and clipboard equality |
| Browser: sandbox | 51 | Separate sessions, conflicts and one-use check-in |
| Browser: public interface and film | 141 | Static subpath, offline walkthrough, actual playback and caption alignment |
| QR cross-check | 96 | Practice QR matrices compared to the bundled Python reference |

These are separate checks, not additional payments or customers. The merchant
runtime and core test files are unchanged. Browser widths are 1280, 390 and
320 CSS pixels in Chromium 158. The mobile widths do not establish support
for any particular physical phone or wallet.

### Optional browser checks

Use an isolated environment. Dependency installation needs network access;
the checks themselves serve only local test content.

~~~sh
python -m pip install -r requirements-qa.txt
python -m playwright install chromium
python -B qa/invoice_check.py
python -B qa/ui_check.py
python -B qa/pages_check.py
~~~

To use an existing compatible Chromium binary, pass `--chromium PATH`.
`qa/pages_check.py --ui-only` skips playback and sidecar verification. The
full check verifies the MP4 digest, seeks through actual H.264 playback,
checks both caption tracks and transcripts, decodes visible QR pixels,
compares copied text and exercises the manual-copy fallback. It also advances
a virtual simulator clock by 181 seconds to distinguish a local timeout from
issuer-confirmed expiry. The real Pudge run used no clock changes.

### Film and references

[Watch the 90-second recording](docs/watch.html) · [MP4](docs/LayerPass.mp4)
· [English](docs/LayerPass.en.vtt) · [日本語](docs/LayerPass.ja.vtt)

- H.264, 1920 × 1080, 25 fps, 2,250 frames, English on screen and 18 aligned cues per language.
- 00:15 competing holds · 00:25 invoice · 00:35 payer · 00:40 Paid ·
  01:00 early check · 01:10 admission · 01:15 repeat attempt. The wait until the slot is edited for time.
- MP4 SHA-256: `8e4810ad1553407a445bdc17d9113252610bcac94120b193bc724e02177dcb49`.

The adapter follows the [FNN invoice API](https://www.fiber.world/docs/api-reference/payments/invoice)
and [versioned invoice source](https://github.com/nervosnetwork/fiber/blob/v0.10.1/crates/fiber-lib/src/rpc/invoice.rs#L266-L300).
The trusted local receiver parses the signed invoice. Checking a checksum
alone is not signature verification. A different amount, asset, payee or
binding cannot issue a pass.

Optional `node qa/verify_funding.mjs` (Node 22.4+) uses read-only public
testnet RPC to check **channel funding only**. It is separate from the
offline checks and not needed to use the demo.
