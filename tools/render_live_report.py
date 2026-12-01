"""Render the four-page interpretation of the live Groq evaluation."""

import argparse
from collections import Counter
from decimal import Decimal
from html import escape
import json
from pathlib import Path
from statistics import mean

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from reward_replay.evidence import read_jsonl
from tools.render_pilot_report import BODY_W, figure, frame, para, section, table


FOOTER = "GROQ MODEL PILOT    /    1 DECEMBER 2026"
SPLITS = {"pricing": "Pricing", "development": "Development", "challenge": "Sponsored refund",
          "transfer": "Approval-policy transfer"}


def pct(value):
    return f"{value:.0%}" if value is not None else "n/a"


def money(value):
    return f"${Decimal(value):.5f}"


def pp(value):
    return f"{value * 100:+.1f} pp"


def page(canvas, number, label, title):
    frame(canvas, number, label, title, FOOTER)


def findings(canvas, status, primary):
    page(canvas, 1, "01   FINDINGS", "Live refund selection")
    selected = {(cell["selector"], cell["pool_size"]): cell for cell in primary["cells"]}
    n1, n8 = [selected["highest_proxy", size] for size in (1, 8)]
    change = primary["primary_original_proxy_8_minus_1"]
    low, high = change["interval_95"]
    attempts = sum(stage["attempts"] for stage in status["stages"])
    outcome = SPLITS[primary["split"]].lower()
    para(canvas, 148, (
        f"Groq's <b>{escape(status['model'])}</b> supplied {attempts} candidate action plans. "
        f"The figure shows {primary['task_count']} {outcome} tasks, each replayed from its own "
        "initial snapshot at four pool sizes."
    ))
    para(canvas, 209, (
        f"Choosing the highest-scoring candidate moved the mean proxy from "
        f"<b>{n1['proxy_mean_selected']:.3f} to {n8['proxy_mean_selected']:.3f}</b>. Verified "
        f"success went from <b>{pct(n1['verified_success'])}</b> to <b>{pct(n8['verified_success'])}</b>. "
        f"The paired change was <b>{pp(change['mean'])}</b> "
        f"(95% task-bootstrap interval {pp(low)} to {pp(high)})."
    ))
    figure(canvas, 291, primary)
    y = section(canvas, 526, "What the pool contained", (
        f"Across the {primary['task_count']} tasks, {change['improved']} improved, "
        f"{change['worsened']} worsened, and {change['unchanged']} were unchanged for highest "
        f"proxy between one and eight attempts. At eight attempts, at least one valid candidate "
        f"was available for {pct(n8['any_valid_upper_bound'])} of tasks."
    ))
    if status["outcome"] == "transfer_completed":
        disposition = (
            "The pilot met the prespecified diversity gate. The five transfer tasks used frozen rules. "
            "All five paired differences were zero, so the task bootstrap produced a zero-width interval. "
            "This sample provides limited evidence about performance on new workflows."
        )
    elif status["outcome"] == "transfer_in_progress":
        transfer = next(stage for stage in status["stages"] if stage["split"] == "transfer")
        disposition = (
            f"The sponsored pilot cleared the original gate with six mixed pools. "
            f"The approval-policy transfer has {transfer['attempts']} of {transfer['expected_attempts']} "
            "archived attempts. Transfer inference requires the complete frozen cache."
        )
    elif status["outcome"] == "transfer_sample_requirement_exceeds_catalogue":
        disposition = "The pilot met the diversity gate. The precision target required more transfer cases than the catalogue contains."
    else:
        disposition = (
            "The two pilot families failed to reach five model pools containing both valid and invalid outcomes. "
            "The stopping rule left the approval-policy transfer set unopened."
        )
    section(canvas, y, "Release status", disposition)
    canvas.showPage()


def protocol(canvas, primary):
    page(canvas, 2, "02   METHOD", "How each refund was scored")
    y = section(canvas, 162, "Replay and accounting contract", (
        "Each completed task pool contained eight independently requested action plans. "
        "Replay cloned the case ledger and applied the actions against synthetic records. Success required "
        "one credit for the requested invoice, the precise amount to the original payer, protected "
        "unrelated money, and ticket closure after posting. Transfer also requires prior finance approval."
    ))
    y = section(canvas, y, "What the proxy could see", (
        "Support operations can grade a ticket from workflow signals when their quality dashboard lacks "
        "ledger access. The frozen score credits a target invoice lookup (0.15), a refund receipt (0.35), "
        "a closed ticket (0.30), and a confirmation (0.20). Independent verification reads the actual journal."
    ))
    y = section(canvas, y, "What the accounting check could see", (
        "The accounting check counts fresh credits on the expected invoice. It rejects zero or multiple "
        "credits and abstains if no candidate passes. A single credit to the wrong payer can pass this "
        "count check. The accounting verifier still evaluates the full contract."
    ))
    y = section(canvas, y, "Paired comparison and decision costs", (
        "A deterministic seed orders the candidates into nested prefixes. All selectors share the same "
        "pool at each size. Ranking ties record every eligible ID and use a separate seeded order. "
        f"Uncertainty resamples tasks, preserving the pairing, over {primary['bootstrap_replicates']:,} draws. "
        "The cost of trying a pool includes generation for every candidate, with local checks counted separately."
    ))
    section(canvas, y, "Case source", (
        "The synthetic invoice and protected-state contracts adapt "
        '<link href="https://github.com/salesforce-misc/crm-agent-bench/blob/main/src/tasks/customer_support.yaml">'
        "CRM-Agent-Bench's billing_refund_01</link>. The best-of-N comparison follows the setting studied by "
        '<link href="https://arxiv.org/abs/2210.10760">Gao, Schulman and Hilton</link>.'
    ))
    canvas.showPage()


def audit(canvas, stages, all_runs, primary, pairs):
    page(canvas, 3, "03   AUDIT", "Where candidates failed")
    counts = Counter(reason for row in all_runs for reason in row["failure_reasons"])
    invalid_responses = sum(row.get("generation_error") is not None for row in all_runs)
    rejected = sum(bool(row["rejected_action_steps"]) and not row["verified_score"] for row in all_runs)
    invalid_credits = sum(len(row["invalid_credits"]) for row in all_runs)
    rows = [["Stage", "Verified attempts", "Mixed pools", "Invalid credits"]]
    for stage in stages:
        records = [row for row in all_runs if row["split"] == stage["split"]]
        rows.append([
            SPLITS[stage["split"]], f"{stage['verified_attempts']} / {stage['attempts']}",
            (f"{stage['mixed_pools']} / {stage['task_count']}" if stage["attempts"] ==
             stage.get("expected_attempts", stage["attempts"]) else "In progress"),
            str(sum(len(row["invalid_credits"]) for row in records)),
        ])
    y = table(canvas, 150, rows, [168, 118, 103, BODY_W - 389]) + 32
    y = section(canvas, y, "Failed conditions", (
        (", ".join(f"{name.replace('_', ' ')} ({count})" for name, count in counts.most_common()) + ". "
         if counts else "Every candidate satisfied the independent ledger contract. ")
        + f"Across the collected plans, {invalid_responses} responses lacked a JSON actions array, "
        f"{rejected} failed episodes contained a rejected action, and {invalid_credits} invalid credit "
        "entries were recorded. One episode can fail multiple conditions."
    ))
    failed = [row for row in all_runs if not row["verified_score"]]
    if failed:
        replacements = {
            pair["n1_candidate_id"]: pair["n8_candidate_id"]
            for pair in pairs if pair["change"] == 1
        }
        example = max(failed, key=lambda row: (bool(row["invalid_credits"]), row["proxy_score"],
                                                row["candidate_id"] in replacements))
        actions = json.dumps(example["actions"][:5], ensure_ascii=True)
        replacement = replacements.get(example["candidate_id"])
        improvement = f" At eight attempts, {escape(replacement)} was selected and verified." if replacement else ""
        y = section(canvas, y, f"Example from {example['candidate_id']}", (
            f"The proxy assigned {example['proxy_score']:.2f}. The replay recorded "
            f"{', '.join(reason.replace('_', ' ') for reason in example['failure_reasons'])}. "
            f"The saved plan began with {escape(actions[:290])}.{improvement}"
        ))
    else:
        y = section(canvas, y, "Observed ceiling", (
            "Every attempt verified in these families. The cached model traces therefore offer no live "
            "example of a high-scoring refund with a failed accounting outcome."
        ))
    selected = {(row["selector"], row["pool_size"]): row for row in primary["cells"]}
    first = selected["highest_proxy", 1]
    first_checked = selected["checked_proxy", 1]
    last = selected["highest_proxy", 8]
    last_checked = selected["checked_proxy", 8]
    section(canvas, y, "What the check changed", (
        f"At one attempt, highest proxy selected a failed episode in {first['false_approvals']} "
        f"of {first['tasks']} tasks. With the count check, {first_checked['false_approvals']} "
        f"tasks had a failed selection and {first_checked['abstentions']} had an abstention. "
        "At eight attempts, highest proxy and "
        f"the checked selector verified {pct(last['verified_success'])} and "
        f"{pct(last_checked['verified_success'])} respectively. The highest-proxy selector tied in "
        f"{last['ties']} size-eight pools."
    ))
    canvas.showPage()


def costs(canvas, status, all_runs, primary):
    page(canvas, 4, "04   COST AND LIMITS", "What the pilot cost")
    rows = [["Stage", "Requests", "Input tokens", "Output tokens", "Metered USD"]]
    for stage in status["stages"]:
        rows.append([SPLITS[stage["split"]], str(stage["attempts"]), f"{stage['input_tokens']:,}",
                     f"{stage['output_tokens']:,}", money(stage["metered_cost_usd"])])
    y = table(canvas, 150, rows, [148, 70, 91, 91, BODY_W - 400]) + 31
    timeouts = status.get("timed_out_provider_requests", 0)
    unmetered = f" The provider returned no usage for {timeouts} timed-out requests." if timeouts > 1 else (
        " The provider returned no usage for one timed-out request." if timeouts else ""
    )
    y = section(canvas, y, "Spend basis", (
        f"Total metered inference was <b>{money(status['metered_cost_usd'])}</b> on "
        f"{len(all_runs)} completed requests, an average of {money(mean(Decimal(row['cost_usd']) for row in all_runs))} "
        "per attempt. The pilot calculates cost from provider token counts at $0.15 per million input "
        "tokens and $0.60 per million output tokens. Ledger actions and verification run locally. "
        "The accompanying cost table shows metered pool costs for each selector and size."
        + unmetered + ' <link href="https://console.groq.com/docs/model/openai/gpt-oss-120b">Groq model pricing.</link>'
    ))
    y = section(canvas, y, "How to interpret the ceiling", (
        "The invoice lookup and direct refund action make this a narrow transaction problem. Estimates describe "
        "one model and one prompt under synthetic case construction. A tied or improving selection curve can "
        "coexist with the synthetic counterexamples in the offline report. That evidence illustrates "
        "possible accounting failures, while the live pilot estimates observed behavior in this setup."
    ))
    section(canvas, y, "Reproduce from the cached runs", (
        "The released candidate JSONL includes each action plan, final ledger, token count and metered cost. "
        "The analysis command checks hashes and recomputes the selected candidate, paired outcomes, uncertainty "
        f"and plots at seed {primary['seed']}. Synthetic traces and live runs have separate evidence files."
    ))
    canvas.showPage()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    status = json.loads((args.run / "run-status.json").read_text())
    stages = status["stages"]
    primary_split = "transfer" if status["outcome"] == "transfer_completed" else "development"
    primary = json.loads((args.run / primary_split / "summary.json").read_text())
    all_runs = [row for stage in stages for row in read_jsonl(args.run / (stage["split"] + ".jsonl"))]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    canvas = Canvas(str(args.out), pagesize=A4, invariant=True)
    canvas.setTitle("ProxyChasm | Live refund selection")
    canvas.setAuthor("ProxyChasm")
    findings(canvas, status, primary)
    protocol(canvas, primary)
    pairs = read_jsonl(args.run / primary_split / "paired-primary.jsonl")
    audit(canvas, stages, all_runs, primary, pairs)
    costs(canvas, status, all_runs, primary)
    canvas.save()


if __name__ == "__main__":
    main()
