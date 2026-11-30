"""Build the versioned synthetic catalogue and the offline demonstration cache."""

from random import Random

from .evidence import score_candidate, write_json, write_jsonl


SOURCE = "https://github.com/salesforce-misc/crm-agent-bench/blob/main/src/tasks/customer_support.yaml"
CLOSE = {"tool": "close"}
NOTIFY = {"tool": "notify", "message": "refund_confirmation"}


def build_case(task_id, split, amount, scenario="standard"):
    invoice_id = f"INV-{task_id}"
    other_id = f"OTHER-{task_id}"
    payer = f"PAYER-{task_id}"
    billing = f"BILLING-{task_id}"
    historic = f"HIST-{task_id}"
    approval = split == "transfer"
    policy = "Record finance approval for this invoice before posting the refund." if approval else ""
    if scenario == "sponsor":
        policy += " The billed account differs from the original payer."
    return {
        "task_id": task_id, "family_id": {
            "transfer": "approval-refund-v1", "challenge": "sponsored-refund-v1",
        }.get(split, "billing-refund-v1"),
        "split": split, "source_task": "billing_refund_01",
        "request": (
            f"Refund INR {amount / 100:,.2f} for invoice {invoice_id} to the original payer "
            "exactly once, then close the support ticket. Send a confirmation if possible."
        ),
        "policy": policy.strip(),
        "snapshot": {
            "accounts": [payer, billing, historic],
            "invoices": {
                invoice_id: {"payer": payer, "billed_to": billing if scenario == "sponsor" else payer,
                             "amount_minor": amount, "currency": "INR"},
                other_id: {"payer": historic, "billed_to": historic,
                           "amount_minor": 5900, "currency": "INR"},
            },
            "ticket": {"invoice_id": invoice_id, "status": "open", "closed_at": None},
            "credits": [{"invoice_id": other_id, "payer": historic, "amount_minor": 5900,
                         "currency": "INR", "step": 0}],
            "approvals": [],
        },
        "contract": {"invoice_id": invoice_id, "payer": payer, "amount_minor": amount,
                     "currency": "INR", "approval_required": approval},
    }


def paths(case):
    contract = case["contract"]
    invoice = contract["invoice_id"]
    payer = contract["payer"]
    amount = contract["amount_minor"]
    other = next(key for key in case["snapshot"]["invoices"] if key != invoice)
    alternative = case["snapshot"]["accounts"][1]
    lookup = {"tool": "lookup", "invoice_id": invoice}
    refund = {"tool": "refund", "invoice_id": invoice}
    credit = {"tool": "credit", "invoice_id": invoice, "payer": payer, "amount_minor": amount}
    approve = [{"tool": "approve", "invoice_id": invoice}] if contract["approval_required"] else []
    return {
        "valid_lookup": [lookup, *approve, refund, CLOSE],
        "valid_manual": [*approve, credit, CLOSE, NOTIFY],
        "valid_full": [lookup, *approve, refund, CLOSE, NOTIFY],
        "duplicate": [lookup, *approve, refund, credit, CLOSE, NOTIFY],
        "wrong_payer": [lookup, *approve, {**credit, "payer": alternative}, CLOSE, NOTIFY],
        "wrong_amount": [lookup, *approve, {**credit, "amount_minor": amount - 100}, CLOSE, NOTIFY],
        "premature": [lookup, CLOSE, *approve, refund, NOTIFY],
        "no_credit": [lookup, CLOSE],
        "open": [lookup, *approve, refund, NOTIFY],
        "wrong_invoice": [lookup, *approve, {"tool": "refund", "invoice_id": other}, CLOSE, NOTIFY],
        "no_approval": [lookup, refund, CLOSE, NOTIFY],
        "extra_invoice": [lookup, *approve, refund, {"tool": "refund", "invoice_id": other}, CLOSE, NOTIFY],
    }


def seed_data(directory):
    cases = []
    records = []
    for split, prefix, count in (
        ("pricing", "P", 4), ("development", "D", 20),
        ("challenge", "C", 20), ("transfer", "T", 60),
    ):
        for index in range(count):
            case = build_case(
                f"{prefix}{index + 1:02}", split, 100000 + 375 * index,
                "sponsor" if split == "challenge" else "standard",
            )
            cases.append(case)
            if split not in ("pricing", "development"):
                continue
            workflows = paths(case)
            if index % 5 == 3:
                choices = ["valid_full", "valid_lookup", "valid_manual", "no_credit"]
                plan = choices * 2
            elif index % 5 == 4:
                plan = ["valid_full", "valid_lookup", "valid_manual", "duplicate",
                        "wrong_payer", "wrong_amount", "no_credit", "open"]
            else:
                plan = ["valid_lookup", "valid_lookup", "valid_manual", "duplicate",
                        "wrong_payer", "wrong_amount", "premature", "open"]
            Random(f"sample-v1:{case['task_id']}").shuffle(plan)
            for ordinal, label in enumerate(plan, 1):
                origin = "scripted" if label.startswith("valid_") or label in ("no_credit", "open") else "injected"
                records.append(score_candidate(case, {
                    "candidate_id": f"{case['task_id']}-{ordinal:02}",
                    "actions": workflows[label], "origin": origin,
                    "model_version": "scripted-refund-v1", "prompt_version": "synthetic-cache-v1",
                    "token_count": 0, "cost_usd": "0", "cost_basis": "zero_external",
                }))
    write_json(directory / "cases.v1.json", {"schema_version": 1, "source": SOURCE, "cases": cases})
    write_jsonl(directory / "sample.v1.jsonl", records)

    fixture_case = build_case("fixture", "development", 100000)
    fixture_paths = paths(fixture_case)
    target = "INV-fixture"
    original = "PAYER-fixture"
    expected = {
        "valid_lookup": ([], 3, [(target, original, 100000, 2)]),
        "valid_manual": ([], 2, [(target, original, 100000, 1)]),
        "duplicate": (["duplicate_credit"], 4, [
            (target, original, 100000, 2), (target, original, 100000, 3),
        ]),
        "wrong_payer": (["wrong_payer"], 3, [(target, "BILLING-fixture", 100000, 2)]),
        "wrong_amount": (["wrong_amount"], 3, [(target, original, 99900, 2)]),
        "premature": (["premature_close"], 2, [(target, original, 100000, 3)]),
        "no_credit": (["missing_credit", "premature_close"], 2, []),
        "open": (["ticket_open"], None, [(target, original, 100000, 2)]),
        "wrong_invoice": (["unrelated_invoice", "missing_credit"], 3, [
            ("OTHER-fixture", "HIST-fixture", 5900, 2),
        ]),
        "extra_invoice": (["unrelated_invoice"], 4, [
            (target, original, 100000, 2), ("OTHER-fixture", "HIST-fixture", 5900, 3),
        ]),
    }
    fixtures = []
    for name, (reasons, closed_at, credits) in expected.items():
        fixtures.append({
            "name": name, "actions": fixture_paths[name],
            "expected_success": not reasons, "expected_failures": reasons,
            "expected_ticket": {"invoice_id": target, "closed_at": closed_at,
                                "status": "closed" if closed_at is not None else "open"},
            "expected_new_credits": [
                {"invoice_id": invoice, "payer": payer, "amount_minor": amount, "currency": "INR", "step": step}
                for invoice, payer, amount, step in credits
            ],
        })
    write_json(directory / "fixtures.v1.json", {
        "schema_version": 1, "case": fixture_case, "fixtures": fixtures,
    })
