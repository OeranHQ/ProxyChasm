"""Recoverable model collection using the original evaluator protocol."""

import argparse
from contextlib import contextmanager
from decimal import Decimal
import fcntl
import json
import math
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from time import sleep
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import urlsplit

from .__main__ import check_freeze, fingerprints
from .evidence import (
    CANDIDATES_PER_TASK, SPLITS, load_cases, nonnegative_cost, read_jsonl,
    score_candidate,
)
from .ledger import canonical, digest
from .model import OUTPUT_LIMIT, PROMPT_VERSION, complete, model_messages


@contextmanager
def cache_lock(path):
    with path.open("a", encoding="utf-8") as stream:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("another collector owns this cache") from error
        yield


def replace_checkpoint(path, content):
    """Sync the replacement before committing it and its directory entry."""
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            temporary.replace(path)
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            temporary.unlink(missing_ok=True)


def validate_endpoint(url):
    parsed = urlsplit(url)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
        raise ValueError("use a model endpoint without embedded credentials, a query, or a fragment")
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost", "::1")
    ):
        raise ValueError("use an HTTPS endpoint or loopback HTTP")


def read_checkpoint(path, layout, manifest_exists, adopt, model, rate):
    if not path.exists():
        return []
    if not manifest_exists and not adopt:
        raise ValueError("existing cache requires --adopt-cache and explicit settings")
    rows = read_jsonl(path)
    if len(rows) > len(layout):
        raise ValueError("cache exceeds the declared number of attempts")
    for (cid, case), row in zip(layout, rows):
        if (row["candidate_id"], row["origin"], row["requested_model"], row["prompt_version"]) != (
            cid, "model", model, PROMPT_VERSION
        ):
            raise ValueError(f"cache diverges at {cid}")
        if row["model_version"] != rows[0]["model_version"]:
            raise ValueError("cache contains multiple provider model identifiers")
        if row != score_candidate(case, row) or row["token_count"] != row["input_tokens"] + row["output_tokens"]:
            raise ValueError(f"cached replay or usage is inconsistent: {cid}")
        cost = rate(row["input_tokens"], row["output_tokens"])
        if nonnegative_cost(row["cost_usd"]) != cost:
            raise ValueError(f"cached cost differs from configured rates: {cid}")
    return rows


def retry_after(error):
    if not isinstance(error, HTTPError) or error.code != 429:
        return None
    value = error.headers.get("Retry-After")
    try:
        delay = float(value)
    except (ValueError, TypeError):
        return None
    return delay if math.isfinite(delay) and delay >= 0 else None


def collect(args, key, send=complete, wait=sleep):
    validate_endpoint(args.url)
    cases = load_cases(args.cases)
    frozen = None
    if args.split == "transfer":
        cases, frozen = check_freeze(cases, SimpleNamespace(
            frozen=args.frozen, command="generate", model=args.model,
        ))
    elif args.frozen:
        raise ValueError("--frozen applies to transfer")
    chosen = [case for case in cases.values() if case["split"] == args.split]
    if not chosen:
        raise ValueError(f"no cases exist for split {args.split}")
    layout = [(f"{case['task_id']}-{i:02}", case) for case in chosen
              for i in range(1, CANDIDATES_PER_TASK + 1)]
    messages = {case["task_id"]: model_messages(case) for case in chosen}
    input_bound = max(len(canonical(value).encode()) for value in messages.values()) + 128
    if args.input_token_bound < input_bound:
        raise ValueError(f"input token bound must be at least {input_bound} for this prompt and catalogue")
    input_rate = nonnegative_cost(args.input_usd_per_million)
    output_rate = nonnegative_cost(args.output_usd_per_million)
    fee = nonnegative_cost(args.request_fee_usd)
    cap = nonnegative_cost(args.max_usd)
    if args.retry_429 < 0 or not math.isfinite(args.max_cooldown) or args.max_cooldown < 0:
        raise ValueError("rate-limit retry count and max cooldown must be nonnegative")

    def rate(input_tokens, output_tokens):
        return fee + (input_rate * input_tokens + output_rate * output_tokens) / 1_000_000

    reserve = rate(args.input_token_bound, OUTPUT_LIMIT)
    contract = {
        "split": args.split, "endpoint": args.url, "requested_model": args.model,
        "input_rate_per_million": str(input_rate), "output_rate_per_million": str(output_rate),
        "request_fee_usd": str(fee), "token_bound": args.input_token_bound,
        "protocol": fingerprints(cases), "freeze_digest": digest(frozen) if frozen else None,
        "candidate_ids": [cid for cid, _ in layout],
    }
    path = Path(args.out)
    manifest = path.with_name(path.name + ".checkpoint.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    with cache_lock(path.with_name(path.name + ".lock")):
        exists = manifest.is_file()
        journal = json.loads(manifest.read_text()) if exists else {
            "schema_version": 1, "contract": contract, "pending": None, "uncertain_requests": [],
        }
        if journal["schema_version"] != 1 or journal["contract"] != contract:
            raise ValueError("checkpoint settings differ from this run")
        rows = read_checkpoint(path, layout, exists, args.adopt_cache, args.model, rate)
        pending = journal["pending"]
        if pending:
            completed = bool(rows) and rows[-1]["candidate_id"] == pending
            if not completed:
                if len(rows) == len(layout) or layout[len(rows)][0] != pending:
                    raise ValueError("checkpoint is inconsistent with the candidate cache")
                if not args.retry_unknown:
                    raise ValueError(f"{pending} may have been billed; reconcile provider usage and pass --retry-unknown to resume")
                journal["uncertain_requests"].append(pending)
            journal["pending"] = None
        spent = sum(nonnegative_cost(row["cost_usd"]) for row in rows)
        buffer = len(journal["uncertain_requests"]) * reserve
        if spent + buffer + (len(layout) - len(rows)) * reserve > cap:
            raise ValueError("spend and remaining reservations exceed --max-usd")
        replace_checkpoint(manifest, canonical(journal) + "\n")
        for cid, case in layout[len(rows):]:
            for attempt in range(args.retry_429 + 1):
                journal["pending"] = cid
                replace_checkpoint(manifest, canonical(journal) + "\n")
                try:
                    response = send(args.url, key, args.model, messages[case["task_id"]])
                except ValueError as error:
                    provider_error = error.__cause__
                    if isinstance(provider_error, HTTPError) and provider_error.code in (401, 403, 404, 429):
                        journal["pending"] = None
                        replace_checkpoint(manifest, canonical(journal) + "\n")
                    delay = retry_after(provider_error)
                    if isinstance(provider_error, HTTPError):
                        provider_error.close()
                    if delay is None or delay > args.max_cooldown or attempt == args.retry_429:
                        raise
                    wait(delay + 0.1)
                else:
                    break
            version, input_tokens, output_tokens, actions, error = response
            charge = rate(input_tokens, output_tokens)
            candidate = score_candidate(case, {
                "candidate_id": cid, "actions": actions, "origin": "model", "model_version": version,
                "requested_model": args.model, "prompt_version": PROMPT_VERSION,
                "input_tokens": input_tokens, "output_tokens": output_tokens,
                "token_count": input_tokens + output_tokens, "cost_usd": str(charge),
                "cost_basis": "metered_tokens", "generation_error": error,
            })
            if rows and version != rows[0]["model_version"]:
                raise ValueError("provider changed model identifier; this response remains unconfirmed")
            rows.append(candidate)
            replace_checkpoint(path, "".join(canonical(row) + "\n" for row in rows))
            journal["pending"] = None
            replace_checkpoint(manifest, canonical(journal) + "\n")
            spent += charge
            if input_tokens > args.input_token_bound or output_tokens > OUTPUT_LIMIT:
                raise ValueError("provider reported usage above the reservation; the recorded result was preserved")
        return len(rows), spent, buffer


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=SPLITS, default="pricing")
    parser.add_argument("--cases", type=Path, default=Path("data/cases.v1.json"))
    parser.add_argument("--frozen", type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-usd", required=True)
    parser.add_argument("--input-token-bound", type=int, default=2048)
    parser.add_argument("--input-usd-per-million", required=True)
    parser.add_argument("--output-usd-per-million", required=True)
    parser.add_argument("--request-fee-usd", default="0")
    parser.add_argument("--retry-429", type=int, default=3)
    parser.add_argument("--max-cooldown", type=float, default=600)
    parser.add_argument("--adopt-cache", action="store_true")
    parser.add_argument("--retry-unknown", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        key = os.environ.get("REPLAY_MODEL_API_KEY")
        if not key:
            raise ValueError("set REPLAY_MODEL_API_KEY in the process environment")
        count, spent, reserved = collect(args, key)
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f"collect: {error}", file=sys.stderr)
        return 1
    print(f"Recorded {count} attempts. Metered USD {spent}; reserved USD {reserved} for unresolved usage.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
