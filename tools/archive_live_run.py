"""Validate and archive the original Groq run, including verified partial progress."""

import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from reward_replay.__main__ import check_freeze, main as replay_cli
from reward_replay.collect import cache_lock
from reward_replay.evidence import load_cases, read_jsonl, score_candidate, write_json, write_jsonl
from reward_replay.model import PROMPT_VERSION


FILES = ("summary.json", "selection.svg", "cost.csv", "per-task.jsonl", "paired-primary.jsonl", "disagreements.jsonl")


def validated_rows(path, cases, model):
    layout = [f"{task_id}-{attempt:02}" for task_id in cases for attempt in range(1, 9)]
    rows = read_jsonl(path)
    if [row["candidate_id"] for row in rows] != layout[:len(rows)]:
        raise ValueError(f"cache order or candidate IDs differ from the run layout: {path}")
    for row in rows:
        if (row["model_version"], row["requested_model"], row["prompt_version"], row["origin"]) != (
            model, model, PROMPT_VERSION, "model"
        ):
            raise ValueError(f"source metadata differs from the run: {row['candidate_id']}")
        if row != score_candidate(cases[row["task_id"]], row):
            raise ValueError(f"ledger or score differs from replay: {row['candidate_id']}")
        if row["token_count"] != row["input_tokens"] + row["output_tokens"]:
            raise ValueError(f"token counts do not reconcile: {row['candidate_id']}")
        if Decimal(row["cost_usd"]) != (
            row["input_tokens"] * Decimal("0.15") + row["output_tokens"] * Decimal("0.60")
        ) / 1_000_000:
            raise ValueError(f"cost does not reconcile: {row['candidate_id']}")
    return rows


def stage(split, cases, rows):
    outcomes = defaultdict(list)
    for row in rows:
        outcomes[row["task_id"]].append(row)
    mixed = sum(len(pool) == 8 and {row["verified_score"] for row in pool} == {0, 1}
                for pool in outcomes.values())
    reasons = Counter(reason for row in rows for reason in row["failure_reasons"])
    return {
        "split": split, "task_count": len(cases), "attempts": len(rows),
        "expected_attempts": 8 * len(cases), "mixed_pools": mixed,
        "verified_attempts": sum(row["verified_score"] for row in rows),
        "metered_cost_usd": str(sum(Decimal(row["cost_usd"]) for row in rows)),
        "input_tokens": sum(row["input_tokens"] for row in rows),
        "output_tokens": sum(row["output_tokens"] for row in rows),
        "failure_reasons": dict(reasons),
    }


def archive(source, published):
    with cache_lock(published.with_name(f".{published.name}.lock")):
        archive_locked(source, published)


def archive_locked(source, published):
    freeze = published / "transfer-freeze.json"
    catalogue = load_cases("data/cases.v1.json")
    transfer, record = check_freeze(catalogue, SimpleNamespace(frozen=freeze, command="inspect"))
    model = record["model"]
    plan = json.loads((published / "transfer-plan.json").read_text())
    collected = []
    for split in ("pricing", "development", "challenge"):
        cases = {task_id: case for task_id, case in catalogue.items() if case["split"] == split}
        rows = validated_rows(published / f"{split}.jsonl", cases, model)
        if len(rows) != len(cases) * 8:
            raise ValueError(f"{split} cache incomplete")
        collected.append(stage(split, cases, rows))
    rows = validated_rows(source, transfer, model)
    result = stage("transfer", transfer, rows)
    complete = result["attempts"] == result["expected_attempts"]
    cache = published / "transfer.jsonl"
    if cache.is_file():
        previous = read_jsonl(cache)
        if rows[:len(previous)] != previous:
            raise ValueError("the source does not extend the published cache")
    destination = published / "transfer"
    if not complete and destination.is_dir():
        raise ValueError("the published transfer already has an analysis bundle")
    with TemporaryDirectory(dir=published) as tmp:
        staging = Path(tmp)
        write_jsonl(staging / "transfer.jsonl", rows)
        if complete:
            bundle = staging / "transfer"
            args = ["analyze", "--split", "transfer", "--frozen", str(freeze),
                    "--cache", str(staging / "transfer.jsonl"), "--out", str(bundle)]
            if replay_cli(args):
                raise ValueError("the frozen transfer did not replay")
            (bundle / "candidates.jsonl").unlink()
            if not destination.exists():
                bundle.replace(destination)
            elif any((bundle / name).read_bytes() != (destination / name).read_bytes() for name in FILES):
                raise ValueError("published analysis differs from the frozen replay")
        (staging / "transfer.jsonl").replace(cache)
    collected.append(result)
    stage_cost = sum(Decimal(item["metered_cost_usd"]) for item in collected)
    runtime_status = source.parent / "run-status.json"
    timeouts = 1
    if source.resolve() != cache.resolve() and runtime_status.is_file():
        count = json.loads(runtime_status.read_text()).get("timed_out_provider_requests", 1)
        if type(count) is int and count >= 1:
            timeouts = count
    elif (published / "run-status.json").is_file():
        timeouts = json.loads((published / "run-status.json").read_text())["timed_out_provider_requests"]
    doc = {
        "outcome": "transfer_completed" if complete else "transfer_in_progress",
        "provider": "Groq", "model": model, "max_cost_usd": "1",
        "metered_cost_usd": str(stage_cost), "stages": collected,
        "transfer_planning": plan, "timed_out_provider_requests": timeouts,
    }
    write_json(published / "run-status.json", doc)
    print(f"Archived transfer {len(rows)}/{len(transfer) * 8}. Total metered USD {stage_cost}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="transfer cache from the original run")
    parser.add_argument("--out", type=Path, default=Path("results/live-groq-2026-12-01"))
    args = parser.parse_args()
    try:
        archive(args.source, args.out)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"archive_live_run: {error}\n")


if __name__ == "__main__":
    main()
