import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reward_replay.__main__ import main
from reward_replay.evidence import load_cases, read_jsonl, write_jsonl
from reward_replay.ledger import digest
from reward_replay.selection import pick


DATA = Path(__file__).resolve().parents[1] / "data"


def test_scorer(trace):
    return float(trace.ticket_status == "closed") - 2


class SelectionTests(unittest.TestCase):
    def test_seed_breaks_ties_and_logs_all_eligible_candidates(self):
        pool = [{"candidate_id": label, "proxy_score": 1, "single_credit_check": label != "C"}
                for label in ("B", "A", "C")]
        for seed in (0, 4107, 11):
            expected = sorted("ABC", key=lambda cid: (digest([seed, "task", "ties", cid]), cid))
            for candidates in (pool, list(reversed(pool))):
                chosen, ties = pick(candidates, "highest_proxy", seed, "task")
                self.assertEqual(ties, expected)
                self.assertEqual(chosen["candidate_id"], ties[0])
                chosen, ties = pick(candidates, "checked_proxy", seed, "task")
                self.assertEqual(ties, [cid for cid in expected if cid != "C"])
                self.assertEqual(chosen["candidate_id"], ties[0])
        self.assertEqual(pick(pool[2:], "checked_proxy", 4107, "task"), (None, []))

    def test_end_to_end_nested_pools_and_scorer_substitution(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            args = ["analyze", "--cases", str(DATA / "cases.v1.json"), "--cache",
                    str(DATA / "sample.v1.jsonl"), "--check-cost-usd", "0.01",
                    "--split", "development", "--bootstrap", "100"]
            with patch("builtins.print"):
                self.assertEqual(main([*args, "--out", str(root / "default")]), 0)
                self.assertEqual(main([*args, "--out", str(root / "custom"),
                                       "--scorer", __name__ + ":test_scorer"]), 0)
            original = json.loads((root / "default" / "summary.json").read_text())
            custom = json.loads((root / "custom" / "summary.json").read_text())
            self.assertEqual(original["primary_original_proxy_8_minus_1"],
                             custom["primary_original_proxy_8_minus_1"])
            self.assertNotEqual(original["cells"][1]["proxy_mean_selected"],
                                custom["cells"][1]["proxy_mean_selected"])
            rows = read_jsonl(root / "default" / "per-task.jsonl")
            for task in sorted({row["task_id"] for row in rows}):
                previous = []
                for size in (1, 2, 4, 8):
                    cell = [row for row in rows if row["task_id"] == task and row["pool_size"] == size]
                    pool = cell[0]["pool_candidate_ids"]
                    self.assertEqual(len(pool), size)
                    self.assertEqual(pool[:len(previous)], previous)
                    self.assertEqual(len(cell), 3)
                    self.assertTrue(all(row["pool_candidate_ids"] == pool for row in cell))
                    self.assertTrue(all(row["selected_candidate_id"] in pool or row["abstained"]
                                        for row in cell))
                    self.assertEqual(cell[-1]["check_count"], size)
                    self.assertEqual(float(cell[-1]["decision_cost_usd"]), size * 0.01)
                    previous = pool
            self.assertTrue(any(row["abstained"] and not row["verified_success"] for row in rows))

    def test_cache_tampering_fails(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            rows = read_jsonl(DATA / "sample.v1.jsonl")
            rows[0]["final_ledger"]["credits"].clear()
            write_jsonl(root / "tampered.jsonl", rows)
            with patch("builtins.print") as log:
                result = main(["analyze", "--split", "pricing", "--cache", str(root / "tampered.jsonl"),
                               "--out", str(root / "unexpected")])
            self.assertEqual(result, 1)
            self.assertFalse((root / "unexpected").exists())
            self.assertIn("differs from offline replay", log.call_args.args[0])

    def test_transfer_requires_unchanged_freeze(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with patch("builtins.print") as log:
                self.assertEqual(main(["analyze", "--split", "transfer", "--out", str(root / "report")]), 1)
                self.assertIn("--frozen is required", log.call_args.args[0])
                self.assertEqual(main(["freeze", "--tasks", "10", "--precision-pp", "15",
                                       "--model", "example-model", "--out", str(root / "freeze.json")]), 0)
                cases = load_cases(DATA / "cases.v1.json")
                self.assertEqual(len(cases), 104)
                record = json.loads((root / "freeze.json").read_text())
                self.assertEqual(len(record["transfer_task_ids"]), 10)
                record["cases_hash"] = "different"
                (root / "freeze.json").write_text(json.dumps(record))
                self.assertEqual(main(["analyze", "--split", "transfer", "--out", str(root / "report"),
                                       "--frozen", str(root / "freeze.json")]), 1)
                self.assertIn("differ from the freeze", log.call_args.args[0])
