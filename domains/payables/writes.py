"""Payables write tools. Each one records a decision for one invoice; the checker runs before each of them."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from domains.payables.policy import Policy
from engine.tools import Tool, ToolFailure


class PaymentArgs(BaseModel):
    vendor_id: str = Field(description="Vendor ID from search_vendors.")
    invoice_number: str = Field(description="Invoice number as printed.")
    po_number: str = Field(description="PO number from get_purchase_order (the stored form).")
    invoice_gstin: str = Field(description="GSTIN as printed on the invoice.")
    amount_inr: float = Field(gt=0, description="Invoice total including GST, in rupees.")
    bank_account: str = Field(description="Account the invoice asks to be paid to, as printed.")


class DecisionArgs(BaseModel):
    vendor_id: str = Field(default="", description="Vendor ID, or empty when the supplier is not on file.")
    invoice_number: str = Field(description="Invoice number as printed.")
    reason_code: str = Field(description="One reason code from the list in this tool's description.")
    detail: str = Field(min_length=3, description="One sentence with the evidence.")


def payment_record(a: PaymentArgs) -> dict[str, Any]:
    """The record a scheduled payment leaves in the run's decisions (the tool's and a person's approval)."""
    return {
        "status": "paid",
        "vendor_id": a.vendor_id.strip().upper(),
        "invoice_number": a.invoice_number,
        "po_number": a.po_number,
        "amount_inr": round(a.amount_inr, 2),
        "bank_account": a.bank_account,
    }


def write_tools(world: dict[str, Any], policy: Policy) -> list[Tool]:
    decisions: list[dict[str, Any]] = world["decisions"]

    def coded(a: DecisionArgs, allowed: list[str], status: str) -> dict[str, Any]:
        if a.reason_code not in allowed:
            raise ToolFailure(f"reason_code must be one of: {', '.join(allowed)}")
        rec = {
            "status": status,
            "vendor_id": a.vendor_id.strip().upper(),
            "invoice_number": a.invoice_number,
            "reason_code": a.reason_code,
            "detail": a.detail,
        }
        decisions.append(rec)
        return {"recorded": rec}

    def schedule_payment(a: PaymentArgs) -> dict[str, Any]:
        rec = payment_record(a)
        decisions.append(rec)
        return {"recorded": rec}

    def hold_invoice(a: DecisionArgs) -> dict[str, Any]:
        return coded(a, policy.reasons.hold, "held")

    def request_approval(a: DecisionArgs) -> dict[str, Any]:
        return coded(a, policy.reasons.ask, "approval_requested")

    return [
        Tool(
            "schedule_payment",
            "Schedule payment of a matched invoice. The checker runs first and may refuse.",
            PaymentArgs,
            schedule_payment,
            writes=True,
        ),
        Tool(
            "hold_invoice",
            "Hold an invoice. reason_code: " + ", ".join(policy.reasons.hold) + ".",
            DecisionArgs,
            hold_invoice,
            writes=True,
        ),
        Tool(
            "request_approval",
            "Send an invoice to a person. reason_code: " + ", ".join(policy.reasons.ask) + ".",
            DecisionArgs,
            request_approval,
            writes=True,
        ),
    ]
