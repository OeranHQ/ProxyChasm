import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tools.build_workbench import build, exhaustive_success


class WorkbenchTests(TestCase):
    def test_exact_sensitivity_averages_ties_and_abstentions(self):
        grouped = {"task": [
            {"original_proxy_score": 1, "verified_score": int(i == 0), "single_credit_check": i == 0}
            for i in range(8)
        ]}
        values = exhaustive_success(grouped)
        self.assertEqual(values["random"], [.125] * 4)
        self.assertEqual(values["highest_proxy"], [.125] * 4)
        self.assertEqual(values["checked_proxy"], [.125, .25, .5, 1])

    def test_build_preserves_datasets_and_transfer_boundary(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "site"
            build(path)
            files = path / "data"
            index = json.loads((files / "index.json").read_text())
            self.assertEqual({row["id"] for row in index["datasets"]},
                             {"stress", "development", "challenge", "pricing", "transfer"})
            stress = json.loads((files / "stress.json").read_text())
            live = json.loads((files / "development.json").read_text())
            self.assertEqual(stress["source"], "constructed")
            self.assertEqual(live["source"], "model")
            self.assertEqual(live["audit"]["invalid_credits"], 0)
            self.assertEqual(live["audit"]["rejected_action_failures"], 4)
            self.assertEqual(live["audit"]["diagnostics"]["action_format"], 4)
            self.assertEqual(live["audit"]["diagnostics"]["accounting"], 0)
            stable = Path(__file__).resolve().parents[1] / "results" / "live-groq-2026-12-01"
            self.assertEqual((files / "development-cost.csv").read_bytes(),
                             (stable / "development" / "cost.csv").read_bytes())
            transfer = json.loads((files / "transfer.json").read_text())
            self.assertEqual(transfer["expected"], 40)
            self.assertEqual((files / "transfer.jsonl").exists(), transfer["status"] == "complete")
            self.assertEqual(transfer["summary"] is not None, transfer["status"] == "complete")
            with self.assertRaisesRegex(ValueError, "output already exists"):
                build(path)
