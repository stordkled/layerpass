"""Cross-check the supplied Pudge run and frames locally. No RPC or payments.

This is a reproducible consistency check, not an independent attestation:
the channel funding is public; an off-chain payment is not a CKB transaction.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"
STEPS = ("preflight", "slot_race", "receiver_open", "copy_read", "route_check",
         "payment_submit", "external_audit", "receiver_paid", "balances", "booked",
         "desk_early", "desk_intake", "used")
NAMES = ("native-contest.png", "native-open.png", "native-booked.png", "native-used.png")
PRICE = 100_000_000
PUDGE = "0x10639e0895502b5688a6be8cf69460d76541bfa4821629d86d62ba0aae3f9606"
FUNDING = "0x9770a589ec162430e8acddc2388215ed881ad3e1d7e771f265d46829294c6b1c"
PAYMENT = "0xeeec6f430acefba8f17f82a148151a81d455e615ba759067de8bf1e22f1d47e8"
BILL = "4bcc95cd28004211f6e798f058f748535c08dc531088a8fb4802d50b0b8f12a7"


def require(cond, label):
    if not cond:
        raise ValueError(label)


def stamp(t):
    data = datetime.fromisoformat(t)
    require(data.utcoffset() == timedelta(hours=9), "expected JST timestamps")
    return data


def verify(doc, folder=EVIDENCE):
    require(doc["format"] == "layerpass.merchant.run.v3", "wrong format")
    rows = doc["events"]
    require(tuple(x["step"] for x in rows) == STEPS, "event order or cardinality")
    t = [stamp(x["at_jst"]) for x in rows]
    require(all(a <= b for a, b in zip(t, t[1:])), "time sequence")
    funding, race, opened, copied, quote, send, ext, paid, delta, booked, early, desk, end = rows

    require(funding["genesis"] == PUDGE and funding["channel_funding_tx"] == FUNDING
            and funding["block_hash"] == "0xe5756d920579e57aa7f088dc6b0de92362dec74fe6e484bbb64f9a1aabb6307c"
            and funding["block_number"] == 23_385_644 and funding["status"] == "committed"
            and funding["output_index"] == 0 and funding["capacity_shannons"] == 700 * PRICE,
            "Pudge funding")
    require(funding["channel"] == "ChannelReady" and funding["direct"] is True
            and funding["version"] == "0.10.1", "channel")
    ids = [funding[k + "_node_fingerprint"] for k in ("sender", "receiver")]
    require(ids[0] != ids[1] and all(re.fullmatch("[a-f0-9]{64}", x) for x in ids),
            "expected distinct public node fingerprints")
    require(race["contexts"] == 2 and race["independent"] is True and
            {race["held"], race["denied"]} == {"A", "B"} and race["held_status"] == 200
            and race["denied_http"] == 409 and race["denied_reason"] == "slot_taken",
            "slot contention")
    start, finish = stamp(race["slot_start_jst"]), stamp(race["slot_end_jst"])
    require(start.isoformat() == "2026-12-15T02:10:00+09:00" and finish-start == timedelta(minutes=10),
            "appointment")
    require(opened["invoice_sha256"] == opened["qr_sha256"] == copied["clipboard_sha256"] == BILL,
            "invoice / QR / copied text disagree")
    require(opened["amount_shannons"] == PRICE and opened["currency"] == "Fibt"
            and opened["receiver_invoice"] == "Open" and opened["ttl_s"] == 180
            and opened["payer_parsed"] is True, "invoice terms")
    require(quote["dry_run"] is True and quote["fee_shannons"] == 0 and send["attempts"] == 1,
            "route or send count")
    require(all(x["payment_hash"] == PAYMENT for x in (opened, send, ext, paid, booked, end))
            and FUNDING != PAYMENT, "inconsistent off-chain hash")
    require(paid["receiver_invoice"] == "Paid", "issuer status")
    require(ext["payer_status"] == "Success" and ext["routing_fee_shannons"] == 0, "external audit")
    issue, submitted = stamp(opened["at_issue_jst"]), stamp(send["submitted_at_jst"])
    require(t[0] <= issue <= t[1] and t[4] <= submitted <= t[5] and t[7] < issue + timedelta(seconds=180),
            "invoice lifecycle")
    for x, field, recorded in ((send, "ack_observed_ms", 6), (ext, "ms_from_submit", 142),
                               (paid, "ms_from_submit", 277)):
        observed = (stamp(x["at_jst"]) - submitted).total_seconds() * 1000
        require(x[field] == recorded and abs(x[field] - observed) <= 2, "observation timing")
    require((funding["sender_liquid_shannons"], funding["receiver_liquid_shannons"]) ==
            (399 * PRICE, 101 * PRICE) and
            (delta["sender_liquid_shannons"], delta["receiver_liquid_shannons"]) ==
            (398 * PRICE, 102 * PRICE), "channel delta")
    require(booked["ticket_count"] == end["booked_events"] == end["used_events"] == 1,
            "pass or redemption count")
    require(early["cli"] == "NOT ADMITTED: outside_window" and
            t[9] <= stamp(early["observed_at_jst"]) <= t[10] < start, "early check")
    admit = stamp(desk["first_at_jst"])
    again = stamp(desk["second_at_jst"])
    require(start <= admit < again <= t[11] < finish and (again - admit).total_seconds() < 2,
            "desk timing")
    require(desk["first"] == "ADMITTED in merchant ledger only; P1 at 2026-12-15 02:10 JST. No machine command sent."
            and desk["second"] == "NOT ADMITTED: invalid_pass" and desk["same_pass"] is True
            and desk["device_command"] is False, "desk verdicts")
    ledger = end["ledger"]
    require(booked["ledger"] == ledger[:3] and [x["state"] for x in ledger] ==
            ["ISSUING", "OPEN", "BOOKED", "USED"], "ledger sequence")
    seconds = [stamp(x["at_jst"]) for x in ledger]
    require(seconds == sorted(seconds) and seconds[0] <= issue < seconds[1] + timedelta(seconds=1)
            and submitted.replace(microsecond=0) <= seconds[2] < issue + timedelta(seconds=180)
            and start <= seconds[3] <= admit < seconds[3] + timedelta(seconds=2), "ledger timing")
    require(set(doc["images_sha256"]) == set(NAMES), "image inventory")
    for name in NAMES:
        img = (folder / name).read_bytes()
        require(img.startswith(b"\x89PNG\r\n\x1a\n") and
                hashlib.sha256(img).hexdigest() == doc["images_sha256"][name], name)


def tamper_cases(doc):
    mutations = [
        (0, "genesis", "mainnet"), (0, "direct", False), (0, "output_index", 1),
        (1, "denied_http", 200), (1, "independent", False), (1, "held", "B"),
        (2, "amount_shannons", 0), (2, "currency", "Fibb"), (2, "qr_sha256", "0" * 64),
        (3, "clipboard_sha256", "1" * 64), (4, "dry_run", False), (5, "attempts", 2),
        (5, "payment_hash", FUNDING), (6, "routing_fee_shannons", 1), (6, "payer_status", "Created"),
        (7, "receiver_invoice", "Received"), (7, "ms_from_submit", 6),
        (8, "receiver_liquid_shannons", 101 * PRICE), (9, "ticket_count", 2),
        (10, "cli", "ADMITTED"), (11, "same_pass", False), (11, "second", "ADMITTED"),
        (11, "first_at_jst", "2026-12-15T02:09:58.000+09:00"),
        (11, "device_command", True), (12, "used_events", 2), (12, "ledger", [])]
    for index, key, value in mutations:
        altered = deepcopy(doc)
        altered["events"][index][key] = value
        yield altered, STEPS[index] + "." + key
    for name in ("missing", "duplicate", "image"):
        altered = deepcopy(doc)
        if name == "missing":
            del altered["events"][3]
        elif name == "duplicate":
            altered["events"].append(altered["events"][-1])
        else:
            altered["images_sha256"][NAMES[2]] = "0" * 64
        yield altered, name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    try:
        doc = json.loads((EVIDENCE / "testnet-run.json").read_text(encoding="utf-8"))
        verify(doc)
        print("PASS: 13 observations, 4 images, QR/text digest match, 1 test CKB, 1 admission.")
        if args.self_test:
            n = 0
            for mutated, tag in tamper_cases(doc):
                try:
                    verify(mutated)
                except ValueError:
                    n += 1
                else:
                    raise ValueError("missed inconsistent input " + tag)
            print(f"PASS: {n} inconsistent variants rejected.")
    except (KeyError, TypeError, OSError, ValueError, IndexError) as exc:
        print("INCONSISTENT:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
