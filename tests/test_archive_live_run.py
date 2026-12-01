from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from reward_replay.evidence import load_cases, score_candidate, write_jsonl
from reward_replay.model import PROMPT_VERSION
from reward_replay.sample import paths
from tools.archive_live_run import archive


ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = ROOT / "results" / "live-groq-2026-12-01"
MODEL = "openai/gpt-oss-120b"


class ArchiveTests(TestCase):
    def test_partial_to_complete_publishes_frozen_analysis_and_replays_idempotently(self):
        cases = load_cases(ROOT / "data" / "cases.v1.json")
        rows = [
            score_candidate(cases[task_id], {
                "candidate_id": f"{task_id}-{i:02}", "actions": paths(cases[task_id])["valid_full"],
                "origin": "model", "model_version": MODEL, "requested_model": MODEL,
                "prompt_version": PROMPT_VERSION, "input_tokens": 100, "output_tokens": 20,
                "token_count": 120, "cost_usd": "0.000027", "cost_basis": "metered_tokens",
                "generation_error": None,
            })
            for task_id in ("T01", "T02", "T03", "T04", "T05") for i in range(1, 9)
        ]
        with TemporaryDirectory() as folder, patch("builtins.print"):
            scratch = Path(folder)
            source = scratch / "local.jsonl"
            destination = scratch / "published"
            destination.mkdir()
            for name in ("pricing.jsonl", "development.jsonl", "challenge.jsonl",
                         "transfer-freeze.json", "transfer-plan.json"):
                copyfile(PUBLISHED / name, destination / name)
            write_jsonl(source, rows[:9])
            archive(source, destination)
            self.assertFalse((destination / "transfer").exists())
            self.assertIn("transfer_in_progress", (destination / "run-status.json").read_text())
            write_jsonl(source, rows)
            archive(source, destination)
            output = (destination / "transfer" / "summary.json").read_bytes()
            self.assertIn(b'"task_count": 5', output)
            self.assertIn("transfer_completed", (destination / "run-status.json").read_text())
            archive(source, destination)
            self.assertEqual((destination / "transfer" / "summary.json").read_bytes(), output)
            write_jsonl(source, rows[:9])
            with self.assertRaisesRegex(ValueError, "does not extend"):
                archive(source, destination)
