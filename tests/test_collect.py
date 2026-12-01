from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from urllib.error import HTTPError

from reward_replay.collect import collect, parse_args
from reward_replay.evidence import read_jsonl
from reward_replay.sample import build_case, paths


class RecoveryTests(TestCase):
    def setUp(self):
        self.scratch = TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.output = Path(self.scratch.name) / "evidence.jsonl"
        self.args = parse_args([
            "--url", "https://example.com/v1/chat/completions", "--model", "test",
            "--out", str(self.output), "--max-usd", "0.03",
            "--input-usd-per-million", "0.15", "--output-usd-per-million", "0.60",
        ])
        self.calls = 0

    def send(self, url, key, model, messages):
        index = self.calls // 8
        self.calls += 1
        case = build_case(f"P{index + 1:02}", "pricing", 100000 + 375 * index)
        return "test-resolved", 100, 20, paths(case)["valid_lookup"], None

    def test_post_send_failure_is_reviewed_and_resume_preserves_prefix(self):
        def interrupt(*args):
            if self.calls == 3:
                raise TimeoutError("lost provider response")
            return self.send(*args)

        with self.assertRaises(TimeoutError):
            collect(self.args, "dummy", send=interrupt)
        prior = read_jsonl(self.output)
        self.assertEqual(len(prior), 3)
        with self.assertRaisesRegex(ValueError, "may have been billed"):
            collect(self.args, "dummy", send=self.send)
        self.assertEqual(self.calls, 3)

        self.args.retry_unknown = True
        count, spent, uncertain = collect(self.args, "dummy", send=self.send)
        self.assertEqual(count, 32)
        self.assertGreater(spent, 0)
        self.assertGreater(uncertain, 0)
        self.assertEqual(read_jsonl(self.output)[:3], prior)
        self.assertEqual(self.calls, 32)
        self.assertEqual(collect(self.args, "dummy", send=self.send)[0], 32)
        self.assertEqual(self.calls, 32)

    def test_retries_explicit_rate_limit_without_a_candidate_or_charge(self):
        delays = []

        def throttled(*args):
            if not delays:
                source = HTTPError(self.args.url, 429, "rate limited", {"Retry-After": "2"}, None)
                raise ValueError("provider asked us to wait") from source
            return self.send(*args)

        count, _, uncertain = collect(self.args, "dummy", send=throttled, wait=delays.append)
        self.assertEqual(delays, [2.1])
        self.assertEqual(count, 32)
        self.assertEqual(uncertain, 0)

    def test_preflight_reserves_input_and_output_and_refuses_drift(self):
        self.args.max_usd = "0.02"
        with self.assertRaisesRegex(ValueError, "remaining reservations"):
            collect(self.args, "dummy", send=self.send)
        self.assertEqual(self.calls, 0)
        self.args.max_usd = "0.03"
        collect(self.args, "dummy", send=self.send)
        self.args.url = "https://elsewhere.example.com/v1/chat/completions"
        with self.assertRaisesRegex(ValueError, "settings differ"):
            collect(self.args, "dummy", send=self.send)
        self.assertEqual(self.calls, 32)
