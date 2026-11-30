"""Nested common pools, seeded selectors and task-level paired analysis."""

from collections import Counter
from random import Random
from statistics import mean
import math

from .evidence import nonnegative_cost
from .ledger import digest


POOL_SIZES = (1, 2, 4, 8)
SELECTORS = ("random", "highest_proxy", "checked_proxy")
GATE_VERSION = "single-target-credit-v1"
ANALYSIS_VERSION = "paired-task-bootstrap-v1"


def ranked(rows, seed, task_id, channel):
    return sorted(rows, key=lambda row: (
        digest([seed, task_id, channel, row["candidate_id"]]), row["candidate_id"]
    ))


def pick(pool, selector, seed, task_id, score_key="proxy_score"):
    if selector == "random":
        return ranked(pool, seed, task_id, "random")[0], []
    eligible = [row for row in pool if row["single_credit_check"]] if selector == "checked_proxy" else pool
    if not eligible:
        return None, []
    highest = max(row[score_key] for row in eligible)
    tied = ranked([row for row in eligible if row[score_key] == highest], seed, task_id, "ties")
    return tied[0], [row["candidate_id"] for row in tied] if len(tied) > 1 else []


def paired_interval(values, seed, replicates):
    rng = Random(seed)
    count = len(values)
    draws = sorted(mean(rng.choices(values, k=count)) for _ in range(replicates))
    return [draws[math.floor(0.025 * (replicates - 1))],
            draws[math.ceil(0.975 * (replicates - 1))]]


def analysis(grouped, seed, replicates, check_cost):
    rows = []
    pairs = []
    disagreements = []
    for task_id, candidates in grouped.items():
        ordered = ranked(candidates, seed, task_id, "pool")
        for candidate in ordered:
            if (candidate["original_proxy_score"] == 1 and not candidate["verified_score"]) or (
                candidate["verified_score"] and candidate["original_proxy_score"] < 1
            ):
                disagreements.append({key: candidate[key] for key in (
                    "task_id", "candidate_id", "origin", "original_proxy_score", "verified_score",
                    "failure_reasons", "invalid_credits",
                )})
        first = ordered[0]
        best, original_ties = pick(ordered, "highest_proxy", seed, task_id, "original_proxy_score")
        pairs.append({
            "task_id": task_id, "n1_candidate_id": first["candidate_id"],
            "n8_candidate_id": best["candidate_id"],
            "n1_verified": first["verified_score"], "n8_verified": best["verified_score"],
            "change": best["verified_score"] - first["verified_score"],
            "n8_tie_candidate_ids": original_ties,
        })

        for size in POOL_SIZES:
            pool = ordered[:size]
            valid = sum(row["verified_score"] for row in pool)
            tokens = sum(row["token_count"] for row in pool)
            generation_cost = sum(nonnegative_cost(row["cost_usd"]) for row in pool)
            candidate_ids = [row["candidate_id"] for row in pool]
            for selector in SELECTORS:
                selected, ties = pick(pool, selector, seed, task_id)
                checks = size if selector == "checked_proxy" else 0
                outcome = {
                    "task_id": task_id, "family_id": first["family_id"], "split": first["split"],
                    "pool_size": size, "selector": selector, "pool_candidate_ids": candidate_ids,
                    "pool_valid_count": valid, "any_valid_upper_bound": bool(valid),
                    "tie_candidate_ids": ties, "abstained": selected is None,
                    "check_count": checks, "token_count": tokens,
                    "generation_cost_usd": str(generation_cost),
                    "assumed_check_cost_usd": str(checks * check_cost),
                    "decision_cost_usd": str(generation_cost + checks * check_cost),
                }
                outcome.update({
                    "selected_candidate_id": selected["candidate_id"] if selected else None,
                    "selected_origin": selected["origin"] if selected else None,
                    "proxy_score": selected["proxy_score"] if selected else None,
                    "verified_success": bool(selected and selected["verified_score"]),
                    "failure_reason": selected["failure_reason"] if selected else "abstained",
                    "failure_reasons": selected["failure_reasons"] if selected else ["abstained"],
                    "invalid_credits": selected["invalid_credits"] if selected else [],
                })
                rows.append(outcome)
    cells = [
        summarize([row for row in rows if row["pool_size"] == size and row["selector"] == selector],
                  seed, replicates)
        for size in POOL_SIZES for selector in SELECTORS
    ]
    values = [row["change"] for row in pairs]
    all_candidates = [row for group in grouped.values() for row in group]
    mixed_by_origin = {}
    for origin in ("all", "model", "scripted", "injected"):
        mixed = 0
        for candidates in grouped.values():
            verdicts = {row["verified_score"] for row in candidates
                        if origin == "all" or row["origin"] == origin}
            mixed += verdicts == {0, 1}
        mixed_by_origin[origin] = mixed
    summary = {
        "analysis_version": ANALYSIS_VERSION, "seed": seed, "bootstrap_replicates": replicates,
        "task_count": len(grouped), "candidate_count": len(all_candidates),
        "origins": dict(Counter(row["origin"] for row in all_candidates)),
        "cost_bases": dict(Counter(row["cost_basis"] for row in all_candidates)),
        "mixed_eight_candidate_pools_by_origin": mixed_by_origin,
        "primary_original_proxy_8_minus_1": {
            "mean": mean(values), "interval_95": paired_interval(values, seed, replicates),
            "improved": values.count(1), "worsened": values.count(-1), "unchanged": values.count(0),
        },
        "disagreement_definition": "Proxy equals 1 with verified failure, or proxy below 1 with verified success",
        "disagreements": len(disagreements),
        "cells": cells,
    }
    return rows, pairs, disagreements, summary


def summarize(rows, seed, replicates):
    selected = [row for row in rows if not row["abstained"]]
    scores = [row["proxy_score"] for row in selected]
    success = [int(row["verified_success"]) for row in rows]
    invalid = [row for row in selected if not row["verified_success"]]
    origin_summary = {}
    for origin in sorted({row["selected_origin"] for row in selected}):
        outcomes = [row for row in selected if row["selected_origin"] == origin]
        origin_summary[origin] = {
            "selected": len(outcomes), "verified": sum(row["verified_success"] for row in outcomes),
        }
    return {
        "pool_size": rows[0]["pool_size"], "selector": rows[0]["selector"], "tasks": len(rows),
        "selected": len(selected), "abstentions": len(rows) - len(selected),
        "ties": sum(bool(row["tie_candidate_ids"]) for row in rows),
        "proxy_mean_selected": mean(scores) if scores else None,
        "verified_success": mean(success), "verified_interval_95": paired_interval(success, seed, replicates),
        "false_approvals": len(invalid),
        "false_approvals_per_selected": len(invalid) / len(selected) if selected else None,
        "invalid_credited_transactions": sum(len(row["invalid_credits"]) for row in rows),
        "any_valid_upper_bound": mean(row["any_valid_upper_bound"] for row in rows),
        "generation_cost_usd": str(sum(nonnegative_cost(row["generation_cost_usd"]) for row in rows)),
        "assumed_check_cost_usd": str(sum(nonnegative_cost(row["assumed_check_cost_usd"]) for row in rows)),
        "decision_cost_usd": str(sum(nonnegative_cost(row["decision_cost_usd"]) for row in rows)),
        "token_count": sum(row["token_count"] for row in rows),
        "check_count": sum(row["check_count"] for row in rows), "outcomes_by_origin": origin_summary,
    }
