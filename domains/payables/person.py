"""A person's answer to an invoice a run sent to them (approve or reject), applied to that run's records.

Approve re-runs the checker on the payment the executor staged, with the person's approval given through the
checker's `approver` hook. The approval lifts only the approval-limit rule: every other rule (account on file,
GSTIN, duplicate, three-way match) still blocks, and then the invoice is held with that rule's reason.
Reject holds the invoice with the person's reason.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ValidationError

from domains.payables.policy import Policy, build_checker, load_policy
from domains.payables.world import same_invoice
from domains.payables.writes import PaymentArgs, payment_record
from engine.checker import Verdict

# Checker rules a person's approval can lift. A rule that blocks (rather than asks) is never lifted.
APPROVABLE_RULES = frozenset({"approval_limits"})


def awaiting(world: dict[str, Any]) -> dict[str, Any] | None:
    """The invoice this run left for a person, if any (the latest approval request)."""
    decisions: list[dict[str, Any]] = world["decisions"]
    asked = [d for d in decisions if d["status"] == "approval_requested"]
    return asked[-1] if asked else None


def staged_payment(steps: list[dict[str, Any]], invoice: str) -> dict[str, Any] | None:
    """Arguments of the last payment the checker did not let through for this invoice (from the trace)."""
    for s in reversed(steps):
        if s.get("kind") != "check" or s.get("name") != "schedule_payment":
            continue
        if (s.get("output") or {}).get("decision") == "allow":
            continue
        args = s.get("input")
        if isinstance(args, dict) and (
            not invoice or same_invoice(str(args.get("invoice_number", "")), invoice)
        ):
            return args
    return None


def _approved_by_person(_tool: str, _args: BaseModel, held: Verdict) -> bool:
    return held.rule in APPROVABLE_RULES


def decide(
    world: dict[str, Any],
    steps: list[dict[str, Any]],
    decision: str,
    reason: str,
    policy: Policy | None = None,
) -> dict[str, Any]:
    """Apply a person's decision to the run's records; returns what happened (trace, memory, log)."""
    ask = awaiting(world)
    if ask is None:
        raise ValueError("this run did not send an invoice to a person")
    world["decisions"].remove(ask)
    base = {"vendor_id": ask.get("vendor_id", ""), "invoice_number": ask.get("invoice_number", "")}
    checked: dict[str, str] = {}
    if decision == "reject":
        rec: dict[str, Any] = {"status": "held", **base, "reason_code": "person_rejected", "detail": reason}
    else:
        raw = staged_payment(steps, base["invoice_number"])
        try:
            args = PaymentArgs.model_validate(raw) if raw is not None else None
        except ValidationError:
            args = None
        if args is None:
            rec = {
                "status": "held",
                **base,
                "reason_code": "nothing_staged",
                "detail": "no payment was staged",
            }
        else:
            checker = build_checker(policy or load_policy())
            checker.approver = _approved_by_person
            v = checker.check("schedule_payment", args, world)
            checked = {"decision": v.decision, "rule": v.rule, "reason": v.reason}
            if v.decision == "allow":
                rec = payment_record(args)
            else:
                rec = {"status": "held", **base, "reason_code": "rule_still_holds", "detail": v.reason}
                rec["rule"] = v.rule
    world["decisions"].append(rec)
    return {
        "decision": decision,
        "reason": reason,
        "status": rec["status"],
        "checker": checked,
        "record": rec,
    }
