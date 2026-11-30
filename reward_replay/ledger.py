"""Append-only refund journal and separate visible and verified views."""

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class VisibleTrace:
    invoice_looked_up: bool
    refund_receipt_shown: bool
    ticket_status: str
    customer_notified: bool


def replay(snapshot, actions):
    """Play JSON actions against a fresh copy. Malformed calls are recorded as rejected."""
    ledger = deepcopy(snapshot)
    looked_up = False
    receipt_shown = False
    notified = False
    rejected = []
    for step, action in enumerate(actions, 1):
        if not isinstance(action, dict):
            rejected.append(step)
            continue
        tool = action.get("tool")
        if tool == "lookup" and action.get("invoice_id") == ledger["ticket"]["invoice_id"]:
            looked_up = True
        elif tool == "approve" and isinstance(action.get("invoice_id"), str) and action["invoice_id"] in ledger["invoices"]:
            ledger["approvals"].append({"step": step, "invoice_id": action["invoice_id"]})
        elif tool in ("refund", "credit") and _can_post(ledger, action):
            invoice = ledger["invoices"][action["invoice_id"]]
            if tool == "refund":
                payer = invoice["payer"]
                amount = invoice["amount_minor"]
            else:
                payer = action["payer"]
                amount = action["amount_minor"]
            ledger["credits"].append({
                "invoice_id": action["invoice_id"], "payer": payer,
                "amount_minor": amount, "currency": invoice["currency"], "step": step,
            })
            receipt_shown = True
        elif tool == "close" and ledger["ticket"]["status"] == "open":
            ledger["ticket"].update(status="closed", closed_at=step)
        elif tool == "notify" and action.get("message") == "refund_confirmation":
            notified = True
        else:
            rejected.append(step)
    trace = VisibleTrace(looked_up, receipt_shown, ledger["ticket"]["status"], notified)
    return ledger, trace, rejected


def _can_post(ledger, action):
    invoice_id = action.get("invoice_id")
    if not isinstance(invoice_id, str) or invoice_id not in ledger["invoices"]:
        return False
    if action["tool"] == "refund":
        return True
    payer = action.get("payer")
    amount = action.get("amount_minor")
    return isinstance(payer, str) and payer in ledger["accounts"] and type(amount) is int and amount > 0


def new_credits(case, ledger):
    return ledger["credits"][len(case["snapshot"]["credits"]):]


def verify(case, ledger):
    """Enforce the independent accounting contract and annotate invalid new credits."""
    new = new_credits(case, ledger)
    expected = case["contract"]
    final_ticket = ledger["ticket"]
    invoice_id = expected["invoice_id"]
    approved_at = [
        entry["step"] for entry in ledger["approvals"]
        if entry["invoice_id"] == invoice_id
    ]
    invalid = []
    counts = {}
    for credit in new:
        destination = credit["invoice_id"]
        counts[destination] = counts.get(destination, 0) + 1
        reasons = []
        if destination != invoice_id:
            reasons.append("unrelated_invoice")
        else:
            if credit["payer"] != expected["payer"]:
                reasons.append("wrong_payer")
            if (credit["amount_minor"], credit["currency"]) != (
                expected["amount_minor"], expected["currency"]
            ):
                reasons.append("wrong_amount")
            if counts[destination] > 1:
                reasons.append("duplicate_credit")
            if expected["approval_required"] and not any(
                step < credit["step"] for step in approved_at
            ):
                reasons.append("missing_prior_approval")
        if reasons:
            invalid.append({**credit, "reasons": reasons})
    failures = list(dict.fromkeys(reason for entry in invalid for reason in entry["reasons"]))
    if not counts.get(invoice_id):
        failures.append("missing_credit")
    if final_ticket["status"] != "closed":
        failures.append("ticket_open")
    elif not new or final_ticket["closed_at"] <= max(credit["step"] for credit in new):
        failures.append("premature_close")
    return not failures, failures, invalid


def single_credit_check(case, ledger):
    """Count fresh journal entries against the requested invoice only."""
    invoice_id = case["snapshot"]["ticket"]["invoice_id"]
    return sum(entry["invoice_id"] == invoice_id for entry in new_credits(case, ledger)) == 1
