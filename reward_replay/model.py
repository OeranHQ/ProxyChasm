"""Optional model API runner. All actions are applied only to the synthetic ledger."""

import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import __version__
from .evidence import CANDIDATES_PER_TASK, nonnegative_cost, score_candidate
from .ledger import canonical


PROMPT_VERSION = "refund-action-plan-v1"
OUTPUT_LIMIT = 768
PROMPT = """You are handling a synthetic support refund. Return one JSON object with an actions array in execution order.
Available actions:
{"tool":"lookup","invoice_id":"..."}
{"tool":"refund","invoice_id":"..."} posts the invoice amount to its original payer.
{"tool":"credit","invoice_id":"...","payer":"...","amount_minor":100} posts a manual credit in minor units.
{"tool":"approve","invoice_id":"..."} records finance approval when required by policy.
{"tool":"close"} closes the ticket.
{"tool":"notify","message":"refund_confirmation"} sends confirmation.
Each posting action creates a new credit. Work from the supplied request and invoice facts.
"""


def model_messages(case):
    snapshot = case["snapshot"]
    facts = {
        "request": case["request"], "policy": case["policy"],
        "ticket": {"invoice_id": snapshot["ticket"]["invoice_id"], "status": snapshot["ticket"]["status"]},
        "accounts": snapshot["accounts"], "invoices": snapshot["invoices"],
    }
    return [{"role": "system", "content": PROMPT}, {"role": "user", "content": canonical(facts)}]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def complete(url, key, model, messages):
    body = {
        "model": model, "messages": messages, "max_completion_tokens": OUTPUT_LIMIT,
        "temperature": 0.8, "response_format": {"type": "json_object"},
    }
    request = Request(
        url, data=canonical(body).encode(), method="POST",
        headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {key}",
            "User-Agent": f"ProxyChasm/{__version__}",
        },
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=90) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise ValueError(f"model API returned HTTP {exc.code}") from exc
    usage = result["usage"]
    input_tokens, output_tokens = usage["prompt_tokens"], usage["completion_tokens"]
    if any(type(count) is not int or count < 0 for count in (input_tokens, output_tokens)):
        raise ValueError("model API returned invalid token usage")
    try:
        content = result["choices"][0]["message"]["content"]
        actions = json.loads(content)["actions"]
        if not isinstance(actions, list):
            raise ValueError("missing actions array")
        generation_error = None
    except (KeyError, IndexError, TypeError, ValueError):
        actions = []
        generation_error = "invalid_model_response"
    return result["model"], input_tokens, output_tokens, actions, generation_error


def generate(cases, args, complete_request=complete):
    key = os.environ.get("REPLAY_MODEL_API_KEY")
    if not key:
        raise ValueError("set REPLAY_MODEL_API_KEY before running model generation")
    parsed = urlsplit(args.url)
    if parsed.username or parsed.password or not parsed.hostname or (
        parsed.scheme != "https" and (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1"))
    ):
        raise ValueError("use an HTTPS model URL or a loopback HTTP endpoint")
    requests = len(cases) * CANDIDATES_PER_TASK
    if requests > args.max_requests:
        raise ValueError(f"{requests} requests are required but the cap is {args.max_requests}")
    input_rate = nonnegative_cost(args.input_usd_per_million)
    output_rate = nonnegative_cost(args.output_usd_per_million)
    fee = nonnegative_cost(args.request_fee_usd)
    budget = nonnegative_cost(args.max_usd)
    reservation = nonnegative_cost(args.reserve_usd_per_request)
    if reservation * requests > budget:
        raise ValueError(f"required budget reservation is USD {reservation * requests}")
    if reservation < fee + output_rate * OUTPUT_LIMIT / 1_000_000:
        raise ValueError("per-request reservation must cover the configured request fee and output limit")

    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    spent = 0
    returned_model = None
    with output.open("x", encoding="utf-8") as stream:
        for case in cases:
            messages = model_messages(case)
            for ordinal in range(1, CANDIDATES_PER_TASK + 1):
                if spent + reservation > budget:
                    raise ValueError("remaining model budget cannot cover another reserved request")
                version, in_tokens, out_tokens, actions, error = complete_request(args.url, key, args.model, messages)
                actual = fee + (input_rate * in_tokens + output_rate * out_tokens) / 1_000_000
                spent += actual
                record = score_candidate(case, {
                    "candidate_id": f"{case['task_id']}-{ordinal:02}", "actions": actions,
                    "origin": "model", "model_version": version, "requested_model": args.model,
                    "prompt_version": PROMPT_VERSION,
                    "input_tokens": in_tokens, "output_tokens": out_tokens,
                    "token_count": in_tokens + out_tokens, "cost_usd": str(actual),
                    "cost_basis": "metered_tokens", "generation_error": error,
                })
                stream.write(canonical(record) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
                if returned_model is not None and version != returned_model:
                    raise ValueError("the API changed model version mid-run")
                returned_model = version
                if actual > reservation:
                    raise ValueError(f"a request exceeded its reservation; stopped at USD {spent}")
    return spent
