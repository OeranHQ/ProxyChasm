from unittest import TestCase

from reward_replay.diagnostics import diagnose, malformed_steps


class DiagnosticsTests(TestCase):
    def test_action_shape_checks_types_and_declared_fields(self):
        actions = [
            {"tool": "refund", "invoice_id": "A"},
            "close",
            {"tool": "credit", "invoice_id": "A", "payer": "B", "amount_minor": True},
            {"tool": "close", "invoice_id": "A"},
            {"tool": "approve"},
        ]
        self.assertEqual(malformed_steps(actions), [2, 3, 4, 5])

    def test_ledger_fault_remains_visible_with_a_malformed_action(self):
        candidate = {"verified_score": 0, "generation_error": None,
                     "invalid_credits": [{"reason": "wrong_payer"}], "actions": ["close"],
                     "rejected_action_steps": [1]}
        self.assertEqual(diagnose(candidate), "accounting")
        candidate["invalid_credits"].clear()
        self.assertEqual(diagnose(candidate), "action_format")
        candidate["actions"] = [{"tool": "refund", "invoice_id": "unknown"}]
        self.assertEqual(diagnose(candidate), "execution")
        candidate["rejected_action_steps"].clear()
        self.assertEqual(diagnose(candidate), "incomplete_workflow")
