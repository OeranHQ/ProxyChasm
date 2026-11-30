"""Command line for replay, selection, and optional model collection."""

import argparse
import json
from pathlib import Path
import sys
from urllib.error import URLError

from . import __version__
from .evidence import load_cases, nonnegative_cost, read_jsonl, verify_cache, write_json, write_jsonl, write_text
from .figure import svg
from .ledger import canonical, digest
from .model import PROMPT_VERSION, generate
from .scoring import PROXY_VERSION, load_scorer
from .selection import ANALYSIS_VERSION, GATE_VERSION, analysis


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="python -m reward_replay", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("analyze", "generate", "freeze"):
        command = commands.add_parser(action, help={
            "analyze": "verify cached runs and compare selectors offline",
            "generate": "collect eight candidates per task through a model API",
            "freeze": "record the analysis and task subset before the transfer run",
        }[action])
        command.add_argument("--cases", type=Path, default=Path("data/cases.v1.json"))
        command.add_argument("--out", type=Path, required=True)
        if action != "freeze":
            command.add_argument("--split", choices=("pricing", "development", "challenge", "transfer"),
                                 default="development" if action == "analyze" else "pricing")
            command.add_argument("--frozen", type=Path, help="required for transfer")
        if action in ("analyze", "freeze"):
            command.add_argument("--seed", type=int, default=4107)
            command.add_argument("--bootstrap", type=int, default=2000)
            command.add_argument("--check-cost-usd", default="0")
        if action == "analyze":
            command.add_argument("--cache", type=Path, default=Path("data/sample.v1.jsonl"))
            command.add_argument("--scorer", help="module:function accepting a VisibleTrace")
        if action == "freeze":
            command.add_argument("--tasks", required=True, type=int)
            command.add_argument("--precision-pp", required=True, type=float)
            command.add_argument("--model", required=True, help="model API identifier fixed for transfer")
        if action == "generate":
            command.add_argument("--url", required=True, help="HTTPS chat-completions endpoint")
            command.add_argument("--model", required=True)
            command.add_argument("--max-requests", required=True, type=int)
            command.add_argument("--max-usd", required=True)
            command.add_argument("--reserve-usd-per-request", required=True)
            command.add_argument("--input-usd-per-million", required=True)
            command.add_argument("--output-usd-per-million", required=True)
            command.add_argument("--request-fee-usd", default="0")
    return parser.parse_args(argv)


def freeze_document(cases, args):
    available = sorted(task_id for task_id, case in cases.items() if case["split"] == "transfer")
    if not 1 <= args.tasks <= len(available):
        raise ValueError(f"--tasks must be between 1 and {len(available)}")
    if not 0 < args.precision_pp <= 100:
        raise ValueError("--precision-pp must be greater than zero and at most 100")
    return {
        "schema_version": 1, "model": args.model,
        "analysis_seed": args.seed, "bootstrap": args.bootstrap,
        "check_cost_usd": str(nonnegative_cost(args.check_cost_usd)),
        "target_interval_half_width_pp": args.precision_pp,
        "transfer_task_ids": available[:args.tasks], **fingerprints(cases),
    }


def fingerprints(cases):
    folder = Path(__file__).resolve().parent
    return {
        "cases_hash": digest(cases),
        "source_hashes": {name: digest((folder / name).read_text()) for name in (
            "__main__.py", "ledger.py", "scoring.py", "selection.py", "evidence.py", "model.py",
        )},
        "proxy_version": PROXY_VERSION, "gate_version": GATE_VERSION,
        "analysis_version": ANALYSIS_VERSION, "prompt_version": PROMPT_VERSION,
    }


def check_freeze(cases, args):
    if args.frozen is None:
        raise ValueError("--frozen is required for the transfer split")
    record = json.loads(args.frozen.read_text())
    if record["schema_version"] != 1 or any(
        record[key] != value for key, value in fingerprints(cases).items()
    ):
        raise ValueError("the evaluation sources or case catalogue differ from the freeze")
    task_ids = record["transfer_task_ids"]
    if not task_ids or len(task_ids) != len(set(task_ids)) or any(
        cases[task_id]["split"] != "transfer" for task_id in task_ids
    ):
        raise ValueError("the freeze must contain distinct transfer task IDs")
    if args.command == "generate" and args.model != record["model"]:
        raise ValueError("requested model differs from the freeze")
    if args.command == "analyze":
        if args.scorer:
            raise ValueError("the transfer split uses the frozen original proxy")
        args.seed = record["analysis_seed"]
        args.bootstrap = record["bootstrap"]
        args.check_cost_usd = record["check_cost_usd"]
    return {task_id: cases[task_id] for task_id in task_ids}, record


def run_analysis(cases, args, frozen):
    scorer = load_scorer(args.scorer)
    candidates = read_jsonl(args.cache)
    grouped = verify_cache(cases, candidates, args.split, scorer)
    if frozen:
        runs = [row for group in grouped.values() for row in group]
        if any(row["origin"] != "model" or row["prompt_version"] != PROMPT_VERSION
               or row.get("requested_model") != frozen["model"] for row in runs):
            raise ValueError("transfer requires model runs collected with the frozen prompt and model")
        if len({row["model_version"] for row in runs}) != 1:
            raise ValueError("transfer requires one model version")
    rows, pairs, disagreements, summary = analysis(
        grouped, args.seed, args.bootstrap, nonnegative_cost(args.check_cost_usd)
    )
    summary.update({
        "split": args.split, "scorer": args.scorer or PROXY_VERSION,
        "gate_version": GATE_VERSION, "selected_cache_hash": digest([
            row for task_id in sorted(grouped)
            for row in sorted(grouped[task_id], key=lambda item: item["candidate_id"])
        ]),
        "freeze_digest": digest(frozen) if frozen else None,
    })
    if frozen:
        args.out.mkdir(parents=True, exist_ok=False)
        summary["target_interval_half_width_pp"] = frozen["target_interval_half_width_pp"]
    args.out.mkdir(parents=True, exist_ok=True)
    write_jsonl(args.out / "candidates.jsonl", [row for group in grouped.values() for row in group])
    write_jsonl(args.out / "per-task.jsonl", rows)
    write_jsonl(args.out / "paired-primary.jsonl", pairs)
    write_jsonl(args.out / "disagreements.jsonl", disagreements)
    write_json(args.out / "summary.json", summary)
    write_text(args.out / "selection.svg", svg(summary))
    cost_lines = ["pool_size,selector,tasks,tokens,generation_usd,checks,assumed_check_usd,decision_usd"]
    for cell in summary["cells"]:
        cost_lines.append(",".join(str(cell[key]) for key in (
            "pool_size", "selector", "tasks", "token_count", "generation_cost_usd",
            "check_count", "assumed_check_cost_usd", "decision_cost_usd",
        )))
    write_text(args.out / "cost.csv", "\n".join(cost_lines) + "\n")
    change = summary["primary_original_proxy_8_minus_1"]["mean"]
    print(f"{args.split}: {summary['task_count']} tasks, {summary['candidate_count']} candidates, "
          f"original proxy 8 minus 1: {change * 100:+.1f} pp. Results: {args.out}")


def main(argv=None):
    args = parse_args(argv)
    try:
        cases = load_cases(args.cases)
        frozen = None
        if getattr(args, "split", None) == "transfer":
            cases, frozen = check_freeze(cases, args)
        elif getattr(args, "frozen", None):
            raise ValueError("--frozen is for the transfer split")
        if getattr(args, "bootstrap", 2000) < 100:
            raise ValueError("--bootstrap must be at least 100")
        if args.command == "freeze":
            document = freeze_document(cases, args)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(canonical(document) + "\n")
            print(f"Frozen {len(document['transfer_task_ids'])} transfer tasks: {args.out}")
        elif args.command == "generate":
            selected = [case for case in cases.values() if case["split"] == args.split]
            if not selected:
                raise ValueError(f"no cases exist for split {args.split}")
            spent = generate(selected, args)
            print(f"Cached {len(selected)} × 8 model attempts. Metered cost: USD {spent}. Results: {args.out}")
        else:
            run_analysis(cases, args, frozen)
        return 0
    except (ValueError, KeyError, ImportError, AttributeError, TypeError, OSError, URLError) as exc:
        print(f"reward_replay: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
