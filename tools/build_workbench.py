"""Build the static ProxyChasm workbench from offline-verified evidence."""

import argparse
from collections import Counter
from decimal import Decimal
from itertools import combinations
import json
from pathlib import Path
import shutil
from statistics import mean
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from reward_replay.__main__ import check_freeze
from reward_replay.diagnostics import FAILURE_CATEGORIES, diagnose
from reward_replay.evidence import load_cases, read_jsonl, verify_cache, write_json, write_jsonl
from reward_replay.ledger import digest, new_credits
from reward_replay.scoring import visible_completion
from reward_replay.selection import POOL_SIZES, SELECTORS, analysis


ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "results" / "live-groq-2026-12-01"
CATALOGUE = ROOT / "data" / "cases.v1.json"
DATASETS = (
    ("stress", "Injected stress test", "development", "constructed", ROOT / "data" / "sample.v1.jsonl"),
    ("development", "Live refund pilot", "development", "model", LIVE / "development.jsonl"),
    ("challenge", "Sponsored refund pilot", "challenge", "model", LIVE / "challenge.jsonl"),
    ("pricing", "Pricing pilot", "pricing", "model", LIVE / "pricing.jsonl"),
    ("transfer", "Approval-policy transfer", "transfer", "model", LIVE / "transfer.jsonl"),
)


def pooled_expectation(pool, selector):
    eligible = pool
    if selector == "checked_proxy":
        eligible = [row for row in pool if row["single_credit_check"]]
    if not eligible:
        return 0
    if selector != "random":
        best = max(row["original_proxy_score"] for row in eligible)
        eligible = [row for row in eligible if row["original_proxy_score"] == best]
    return mean(row["verified_score"] for row in eligible)


def exhaustive_success(grouped):
    """Expected success over all equally likely subsets and uniformly broken ties."""
    return {
        selector: [
            mean(mean(pooled_expectation(pool, selector) for pool in combinations(rows, size))
                 for rows in grouped.values())
            for size in POOL_SIZES
        ] for selector in SELECTORS
    }


def candidate_view(case, candidate):
    fields = (
        "candidate_id", "origin", "actions", "proxy_score", "verified_score", "failure_reasons",
        "invalid_credits", "single_credit_check", "rejected_action_steps", "cost_usd", "token_count",
        "final_state_hash",
    )
    ledger = candidate["final_ledger"]
    return {
        **{key: candidate[key] for key in fields},
        "diagnostic": diagnose(candidate),
        "credits": new_credits(case, ledger),
        "ticket": ledger["ticket"],
        "approvals": ledger["approvals"],
    }


def stage_data(cases, dataset):
    ident, label, split, origin, path = dataset
    frozen = None
    if split == "transfer":
        cases, frozen = check_freeze(
            cases, SimpleNamespace(frozen=LIVE / "transfer-freeze.json", command="inspect")
        )
    expected = sum(case["split"] == split for case in cases.values()) * 8
    raw = read_jsonl(path) if path.exists() else []
    relevant = [row for row in raw if row["split"] == split]
    if frozen and (LIVE / "run-status.json").is_file():
        status = json.loads((LIVE / "run-status.json").read_text())
        transfer_stage = next(stage for stage in status["stages"] if stage["split"] == "transfer")
        if transfer_stage["attempts"] != len(relevant):
            raise ValueError("transfer archive is being updated; rebuild after publication finishes")
    meta = {
        "id": ident, "label": label, "source": origin, "split": split,
        "captured": len(relevant), "expected": expected,
    }
    if len(relevant) < expected and split == "transfer":
        return {**meta, "status": "incomplete", "summary": None, "tasks": []}
    grouped = verify_cache(cases, raw, split, visible_completion)
    if frozen:
        records = [row for rows in grouped.values() for row in rows]
        if len({row["model_version"] for row in records}) != 1 or any(
            row["origin"] != "model" or row["requested_model"] != frozen["model"]
            or row["prompt_version"] != frozen["prompt_version"] for row in records
        ):
            raise ValueError("transfer cache differs from frozen model or prompt")
    seed = frozen["analysis_seed"] if frozen else 4107
    draws = frozen["bootstrap"] if frozen else 2000
    decisions, pairs, _, summary = analysis(
        grouped, seed, draws, Decimal(frozen["check_cost_usd"] if frozen else 0)
    )
    decisions_by_task = {key: [] for key in grouped}
    for row in decisions:
        decisions_by_task[row["task_id"]].append(row)
    tasks = [
        {
            "id": pair["task_id"], "request": cases[pair["task_id"]]["request"],
            "policy": cases[pair["task_id"]]["policy"], "change": pair["change"],
            "contract": cases[pair["task_id"]]["contract"],
            "candidates": [candidate_view(cases[pair["task_id"]], row)
                           for row in grouped[pair["task_id"]]],
            "decisions": decisions_by_task[pair["task_id"]],
        } for pair in pairs
    ]
    candidates = [candidate for task in tasks for candidate in task["candidates"]]
    failures = [row for row in candidates if not row["verified_score"]]
    diagnostics = Counter(row["diagnostic"] for row in failures)
    audit = {
        "diagnostics": {key: diagnostics[key] for key in FAILURE_CATEGORIES},
        "verified": len(candidates) - len(failures),
        "rejected_action_failures": sum(bool(row["rejected_action_steps"]) for row in failures),
        "invalid_credits": sum(len(row["invalid_credits"]) for row in candidates),
        "failure_counts": dict(Counter(reason for row in failures for reason in row["failure_reasons"])),
    }
    return {
        **meta, "status": "complete", "summary": summary, "tasks": tasks,
        "audit": audit, "exact_success": exhaustive_success(grouped),
        "evidence_hash": digest(relevant),
    }


def cost_csv(summary):
    fields = (
        "pool_size", "selector", "tasks", "token_count", "generation_cost_usd",
        "check_count", "assumed_check_cost_usd", "decision_cost_usd",
    )
    lines = ["pool_size,selector,tasks,tokens,generation_usd,checks,assumed_check_usd,decision_usd"]
    lines.extend(",".join(str(cell[field]) for field in fields) for cell in summary["cells"])
    return "\n".join(lines) + "\n"


def build(output):
    if output.exists():
        raise ValueError(f"output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    cases = load_cases(CATALOGUE)
    with TemporaryDirectory(dir=output.parent) as scratch:
        staged = Path(scratch) / "site"
        shutil.copytree(ROOT / "web", staged)
        data = staged / "data"
        data.mkdir()
        index = []
        for dataset in DATASETS:
            result = stage_data(cases, dataset)
            ident = result["id"]
            write_json(data / f"{ident}.json", result)
            index.append({key: result[key] for key in ("id", "label", "status", "source", "captured", "expected")})
            if result["status"] == "complete":
                source = dataset[-1]
                records = [row for row in read_jsonl(source) if row["split"] == result["split"]]
                write_jsonl(data / f"{ident}.jsonl", records)
                (data / f"{ident}-cost.csv").write_text(cost_csv(result["summary"]), encoding="utf-8")
        shutil.copyfile(ROOT / "results" / "pilot-report.pdf", data / "stress-report.pdf")
        live_report = LIVE / "pilot-report.pdf"
        if live_report.exists():
            shutil.copyfile(live_report, data / "live-report.pdf")
        write_json(data / "index.json", {"datasets": index, "live_report": live_report.exists()})
        for file in data.iterdir():
            file.chmod(0o644)
        staged.replace(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "site")
    args = parser.parse_args()
    try:
        build(args.out)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"build_workbench: {error}\n")
    print(f"Workbench built at {args.out}")


if __name__ == "__main__":
    main()
