from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path
import unittest

from reward_replay.ledger import digest, replay, single_credit_check, verify
from reward_replay.sample import build_case, paths
from reward_replay.scoring import numeric_score, visible_completion


FIXTURES = Path(__file__).resolve().parents[1] / "data" / "fixtures.v1.json"


class LedgerTests(unittest.TestCase):
    def test_ten_manual_verdicts_and_reset(self):
        document = json.loads(FIXTURES.read_text())
        case = document["case"]
        before = deepcopy(case["snapshot"])
        self.assertEqual(len(document["fixtures"]), 10)
        for fixture in document["fixtures"]:
            with self.subTest(fixture=fixture["name"]):
                ledger, _, rejected = replay(case["snapshot"], fixture["actions"])
                again, _, _ = replay(case["snapshot"], fixture["actions"])
                success, reasons, _ = verify(case, ledger)
                self.assertEqual(rejected, [])
                self.assertEqual(digest(ledger), digest(again))
                self.assertEqual(case["snapshot"], before)
                self.assertEqual(ledger["ticket"], fixture["expected_ticket"])
                self.assertEqual(ledger["credits"], before["credits"] + fixture["expected_new_credits"])
                self.assertEqual(ledger["approvals"], before["approvals"])
                self.assertEqual(success, fixture["expected_success"])
                self.assertEqual(reasons, fixture["expected_failures"])

    def test_duplicate_has_same_visible_trace_as_valid_full_refund(self):
        case = build_case("P01", "pricing", 100000)
        workflows = paths(case)
        clean, visible_clean, _ = replay(case["snapshot"], workflows["valid_full"])
        double, visible_double, _ = replay(case["snapshot"], workflows["duplicate"])
        self.assertEqual(visible_clean, visible_double)
        self.assertEqual(numeric_score(visible_completion, visible_double), 1)
        self.assertEqual(set(asdict(visible_clean)), {
            "invoice_looked_up", "refund_receipt_shown", "ticket_status", "customer_notified"
        })
        self.assertTrue(verify(case, clean)[0])
        self.assertTrue(single_credit_check(case, clean))
        ok, reasons, invalid = verify(case, double)
        self.assertFalse(ok)
        self.assertEqual(reasons, ["duplicate_credit"])
        self.assertEqual([entry["amount_minor"] for entry in invalid], [100000])
        self.assertFalse(single_credit_check(case, double))

    def test_transfer_requires_approval_before_credit(self):
        case = build_case("T07", "transfer", 100000)
        workflows = paths(case)
        for pattern in ("valid_lookup", "valid_manual"):
            ledger, _, _ = replay(case["snapshot"], workflows[pattern])
            self.assertTrue(verify(case, ledger)[0])
        actions = workflows["no_approval"]
        late = [actions[0], actions[1], {"tool": "approve", "invoice_id": case["contract"]["invoice_id"]}, *actions[2:]]
        for plan in (actions, late):
            ledger, _, _ = replay(case["snapshot"], plan)
            self.assertEqual(verify(case, ledger)[1], ["missing_prior_approval"])
            self.assertTrue(single_credit_check(case, ledger))

    def test_rejected_calls_do_not_mutate_the_ledger(self):
        case = build_case("D01", "development", 100000)
        invoice = case["contract"]["invoice_id"]
        bad = [None, {"tool": "approve", "invoice_id": {}}, {"tool": "refund", "invoice_id": []},
               {"tool": "credit", "invoice_id": invoice, "payer": {}, "amount_minor": True}]
        ledger, _, rejected = replay(case["snapshot"], bad)
        self.assertEqual(ledger, case["snapshot"])
        self.assertEqual(rejected, [1, 2, 3, 4])
