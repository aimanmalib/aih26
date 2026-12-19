"""A person's answer to an invoice a run sent to them (approve or reject), applied to that run's records.

Approve re-runs the checker on the payment the executor staged, with the person's approval given through
the checker's `approver` hook. When the agents asked a person without staging a payment (what a live run
does over the limit), the payment is built from their own lookups in the trace (PO, GSTIN, amount) and the
bank account printed on the invoice, and only when the vendor master knows that account (on file or a
requested change). The approval lifts only the approval-limit rule: every other rule (account on file,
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


def _last_input(steps: list[dict[str, Any]], tool: str, key: str, vendor: str = "") -> Any:
    """The latest successful lookup of `tool` in the trace (any agent), optionally for this vendor."""
    for s in reversed(steps):
        if s.get("kind") != "tool" or s.get("name") != tool or s.get("error"):
            continue
        inp, out = s.get("input") or {}, s.get("output") or {}
        if vendor and out.get("vendor_id", inp.get("vendor_id", vendor)) != vendor:
            continue
        if inp.get(key) not in (None, ""):
            return inp[key]
    return None


def _printed_account(world: dict[str, Any], vendor: str, task: str) -> str | None:
    """The vendor-master account (on file or a requested change) printed on the invoice; the change wins."""
    v = world["vendors"].get(vendor)
    if v is None:
        return None
    text = "".join(task.split()).upper()
    known = [c["new_account"] for c in v["bank_changes"]] + [v["bank_account"]]
    for acct in known:
        if "".join(acct.split()).upper() in text:
            return str(acct)
    return None


def payment_from_lookups(
    world: dict[str, Any], steps: list[dict[str, Any]], ask: dict[str, Any], task: str
) -> dict[str, Any] | None:
    """The payment a person approves when none was staged: the agents' lookups and the printed account."""
    vendor = str(ask.get("vendor_id", "")).strip().upper()
    raw = {
        "vendor_id": vendor,
        "invoice_number": ask.get("invoice_number", ""),
        "po_number": _last_input(steps, "get_purchase_order", "po_number", vendor),
        "invoice_gstin": _last_input(steps, "validate_gstin", "gstin"),
        "amount_inr": _last_input(steps, "search_invoices", "amount_inr", vendor),
        "bank_account": _printed_account(world, vendor, task),
    }
    if any(v in (None, "") for v in raw.values()):
        return None
    return raw


def _approved_by_person(_tool: str, _args: BaseModel, held: Verdict) -> bool:
    return held.rule in APPROVABLE_RULES


def decide(
    world: dict[str, Any],
    steps: list[dict[str, Any]],
    decision: str,
    reason: str,
    policy: Policy | None = None,
    task: str = "",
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
        raw = staged_payment(steps, base["invoice_number"]) or payment_from_lookups(world, steps, ask, task)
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
