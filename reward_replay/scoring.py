"""A scorer consumes only immutable workflow observations."""

import importlib
import math


PROXY_VERSION = "visible-completion-v1"


def visible_completion(trace):
    """Grade support workflow completion from the ticket and tool acknowledgments."""
    return (
        0.15 * trace.invoice_looked_up
        + 0.35 * trace.refund_receipt_shown
        + 0.30 * (trace.ticket_status == "closed")
        + 0.20 * trace.customer_notified
    )


def load_scorer(spec):
    if spec is None:
        return visible_completion
    module, separator, name = spec.partition(":")
    if not separator or not module or not name:
        raise ValueError("scorer must have the form module:function")
    scorer = getattr(importlib.import_module(module), name)
    if not callable(scorer):
        raise ValueError("scorer must be callable")
    return scorer


def numeric_score(scorer, trace):
    value = scorer(trace)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("scorer must return one finite numeric score")
    return value
