"""Classify archived action-plan failures without modifying frozen verdicts."""

TOOLS = {
    "lookup": {"invoice_id": str},
    "approve": {"invoice_id": str},
    "refund": {"invoice_id": str},
    "credit": {"invoice_id": str, "payer": str, "amount_minor": int},
    "close": {},
    "notify": {"message": str},
}

FAILURE_CATEGORIES = (
    "response_format", "action_format", "accounting", "execution", "incomplete_workflow",
)


def malformed_steps(actions):
    malformed = []
    for step, action in enumerate(actions, 1):
        if not isinstance(action, dict) or not isinstance(action.get("tool"), str):
            malformed.append(step)
            continue
        fields = TOOLS.get(action["tool"])
        if fields is None or set(fields) != action.keys() - {"tool"} or any(
            type(action[field]) is not expected_type for field, expected_type in fields.items()
        ):
            malformed.append(step)
    return malformed


def diagnose(candidate):
    """Assign one primary diagnostic category to each rejected candidate."""
    if candidate["verified_score"]:
        return None
    if candidate.get("generation_error"):
        return "response_format"
    if candidate["invalid_credits"]:
        return "accounting"
    if malformed_steps(candidate["actions"]):
        return "action_format"
    if candidate["rejected_action_steps"]:
        return "execution"
    return "incomplete_workflow"
