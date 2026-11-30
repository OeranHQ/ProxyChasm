"""Read, validate, and replay saved candidate records."""

from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .ledger import canonical, digest, replay, single_credit_check, verify
from .scoring import numeric_score, visible_completion


SPLITS = ("pricing", "development", "challenge", "transfer")
ORIGINS = ("scripted", "injected", "model")
CANDIDATES_PER_TASK = 8


def read_jsonl(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_text(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            temporary.replace(path)
        finally:
            if temporary.exists():
                temporary.unlink()


def write_json(path, value):
    write_text(path, json.dumps(value, indent=2, allow_nan=False) + "\n")


def write_jsonl(path, rows):
    write_text(path, "".join(canonical(row) + "\n" for row in rows))


def load_cases(path):
    document = json.loads(Path(path).read_text())
    if document["schema_version"] != 1:
        raise ValueError("unsupported case catalogue schema")
    cases = {}
    for case in document["cases"]:
        if case["task_id"] in cases or case["split"] not in SPLITS:
            raise ValueError(f"invalid case membership: {case['task_id']}")
        cases[case["task_id"]] = case
    return cases


def nonnegative_cost(value):
    try:
        cost = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("cost_usd must be a finite nonnegative decimal") from exc
    if not cost.is_finite() or cost < 0:
        raise ValueError("cost_usd must be a finite nonnegative decimal")
    return cost


def score_candidate(case, candidate, scorer=visible_completion):
    if candidate["origin"] not in ORIGINS:
        raise ValueError("unknown candidate origin")
    if type(candidate["token_count"]) is not int or candidate["token_count"] < 0:
        raise ValueError("token_count must be a nonnegative integer")
    if candidate["cost_basis"] not in ("zero_external", "metered_tokens", "invoiced"):
        raise ValueError("unknown candidate cost basis")
    if not isinstance(candidate["actions"], list):
        raise ValueError("candidate actions must be a list")
    cost = nonnegative_cost(candidate["cost_usd"])
    ledger, trace, rejected = replay(case["snapshot"], candidate["actions"])
    success, reasons, invalid = verify(case, ledger)
    return {
        **candidate, "schema_version": 1,
        "task_id": case["task_id"], "family_id": case["family_id"], "split": case["split"],
        "initial_state_hash": digest(case["snapshot"]),
        "final_ledger": ledger, "final_state_hash": digest(ledger),
        "proxy_score": numeric_score(scorer, trace),
        "original_proxy_score": visible_completion(trace), "verified_score": int(success),
        "failure_reason": reasons[0] if reasons else None, "failure_reasons": reasons,
        "invalid_credits": invalid, "single_credit_check": single_credit_check(case, ledger),
        "rejected_action_steps": rejected, "cost_usd": str(cost),
    }


def verify_cache(cases, candidates, split, scorer):
    expected = {task_id for task_id, case in cases.items() if case["split"] == split}
    if not expected:
        raise ValueError(f"no cases exist for split {split}")
    grouped = {task_id: [] for task_id in sorted(expected)}
    seen = set()
    for candidate in candidates:
        if candidate["schema_version"] != 1:
            raise ValueError("unsupported candidate record schema")
        task_id = candidate["task_id"]
        if task_id not in cases or candidate["split"] != cases[task_id]["split"]:
            raise ValueError(f"unknown or misclassified task: {task_id}")
        if task_id not in expected:
            continue
        cid = candidate["candidate_id"]
        if not isinstance(cid, str) or not cid or cid in seen:
            raise ValueError(f"invalid or repeated candidate ID: {cid}")
        seen.add(cid)
        rescored = score_candidate(cases[task_id], candidate, scorer)
        for key in ("family_id", "initial_state_hash", "final_state_hash", "final_ledger",
                    "verified_score", "failure_reason", "failure_reasons", "invalid_credits",
                    "single_credit_check", "rejected_action_steps", "original_proxy_score"):
            if candidate[key] != rescored[key]:
                raise ValueError(f"{cid}: {key} differs from offline replay")
        grouped[task_id].append(rescored)
    for task_id, rows in grouped.items():
        if len(rows) != CANDIDATES_PER_TASK:
            raise ValueError(f"{task_id}: expected {CANDIDATES_PER_TASK} cached candidates, got {len(rows)}")
    return grouped
