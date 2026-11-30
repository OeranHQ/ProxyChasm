from argparse import Namespace
from copy import deepcopy
from decimal import Decimal
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reward_replay import __version__
from reward_replay.evidence import read_jsonl
from reward_replay.model import complete, generate, model_messages
from reward_replay.sample import build_case, paths


class ModelTests(unittest.TestCase):
    def test_prompt_is_invariant_to_hidden_annotations(self):
        case = build_case("T01", "transfer", 100000)
        changed = deepcopy(case)
        changed["contract"]["payer"] = "PRIVATE-EXPECTED-PAYER"
        changed["contract"]["approval_required"] = False
        changed["expected_success"] = True
        changed["split"] = "PRIVATE-SPLIT"
        self.assertEqual(model_messages(case), model_messages(changed))
        fields = json.loads(model_messages(case)[1]["content"])
        self.assertEqual(set(fields), {"request", "policy", "ticket", "accounts", "invoices"})

    def test_openai_compatible_response_uses_metered_tokens(self):
        raw = {"model": "test-2026", "usage": {"prompt_tokens": 42, "completion_tokens": 5},
               "choices": [{"message": {"content": '{"actions":[{"tool":"close"}]}'}}]}
        with patch("reward_replay.model.build_opener") as opener:
            opener.return_value.open.return_value = io.StringIO(json.dumps(raw))
            result = complete("https://example.com/v1/chat/completions", "test-key", "test", [])
            request = opener.return_value.open.call_args.args[0]
        self.assertEqual(result, ("test-2026", 42, 5, [{"tool": "close"}], None))
        self.assertEqual(json.loads(request.data)["response_format"], {"type": "json_object"})
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.get_header("User-agent"), f"ProxyChasm/{__version__}")

    def test_generate_checks_budget_and_persists_eight_results(self):
        case = build_case("P01", "pricing", 100000)
        requests = []

        def request(url, key, model, messages):
            requests.append(messages)
            return "test-2026", 100, 20, paths(case)["valid_lookup"], None

        with TemporaryDirectory() as folder, patch.dict(os.environ, {"REPLAY_MODEL_API_KEY": "test-key"}):
            path = Path(folder) / "cache.jsonl"
            args = Namespace(url="https://example.com/v1/chat/completions", model="test",
                             max_requests=7, max_usd="0.08", reserve_usd_per_request="0.01",
                             input_usd_per_million="1", output_usd_per_million="2",
                             request_fee_usd="0", out=path)
            with self.assertRaisesRegex(ValueError, "requests are required"):
                generate([case], args, request)
            self.assertEqual(requests, [])
            args.max_requests = 8
            self.assertEqual(generate([case], args, request), Decimal("0.00112"))
            rows = read_jsonl(path)
            self.assertEqual(len(rows), 8)
            self.assertTrue(all(row["verified_score"] and row["token_count"] == 120 for row in rows))
            with self.assertRaises(FileExistsError):
                generate([case], args, request)
            self.assertEqual(len(requests), 8)
