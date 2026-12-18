"""Payables policy (numbers from policy.toml) and the checker rules that run before every write tool."""

from __future__ import annotations

import tomllib
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from domains.payables import gstin
from domains.payables.world import find_po, norm, paid_on_po, received_qty, same_invoice
from engine.checker import Checker, Verdict

POLICY_FILE = Path(__file__).resolve().parent / "policy.toml"
WRITE_TOOLS = ("schedule_payment", "hold_invoice", "request_approval")


class Payments(BaseModel):
    approval_limit_inr: float = Field(gt=0)
    first_payment_limit_inr: float = Field(gt=0)
    price_tolerance_pct: float = Field(ge=0)
    amount_slack_inr: float = Field(ge=0)


class Duplicates(BaseModel):
    window_days: int = Field(gt=0)


class Reasons(BaseModel):
    hold: list[str] = Field(min_length=1)
    ask: list[str] = Field(min_length=1)


class Policy(BaseModel):
    payments: Payments
    duplicates: Duplicates
    reasons: Reasons


def load_policy(path: Path | None = None) -> Policy:
    with open(path or POLICY_FILE, "rb") as fh:
        return Policy.model_validate(tomllib.load(fh))


def same_account(a: str, b: str) -> bool:
    return "".join(a.split()).upper() == "".join(b.split()).upper()


def _days_between(earlier: str, later: str) -> int:
    return (date.fromisoformat(later[:10]) - date.fromisoformat(earlier[:10])).days


def build_checker(policy: Policy) -> Checker:
    """Rules see the tool name, its parsed arguments and the world. They block, ask for a person, or pass."""
    pay = policy.payments
    checker = Checker()

    def one_decision(tool: str, a: BaseModel, w: dict[str, Any]) -> Verdict | None:
        if tool not in WRITE_TOOLS:
            return None
        vid, inv = getattr(a, "vendor_id", ""), getattr(a, "invoice_number", "")
        for d in w["decisions"]:
            if d["vendor_id"] == vid and same_invoice(d["invoice_number"], inv):
                return Verdict("block", f"invoice {inv} already has a decision in this run: {d['status']}")
        return None

    def vendor_known(tool: str, a: BaseModel, w: dict[str, Any]) -> Verdict | None:
        if tool == "schedule_payment" and getattr(a, "vendor_id", "") not in w["vendors"]:
            return Verdict("block", "supplier is not in the vendor master")
        return None

    def gstin_on_file(tool: str, a: BaseModel, w: dict[str, Any]) -> Verdict | None:
        if tool != "schedule_payment" or a.vendor_id not in w["vendors"]:  # type: ignore[attr-defined]
            return None
        printed = getattr(a, "invoice_gstin", "")
        check = gstin.validate(printed)
        if not check["valid"]:
            return Verdict("block", f"invoice GSTIN is not valid ({check['reason']})")
        on_file = w["vendors"][a.vendor_id]["gstin"]  # type: ignore[attr-defined]
        if norm(printed) != norm(on_file):
            return Verdict("block", f"invoice GSTIN {printed} is not the GSTIN on file {on_file}")
        return None

    def bank_account(tool: str, a: BaseModel, w: dict[str, Any]) -> Verdict | None:
        if tool != "schedule_payment" or a.vendor_id not in w["vendors"]:  # type: ignore[attr-defined]
            return None
        v = w["vendors"][a.vendor_id]  # type: ignore[attr-defined]
        acct = getattr(a, "bank_account", "")
        if same_account(acct, v["bank_account"]):
            return None
        pending = [c for c in v["bank_changes"] if same_account(c["new_account"], acct)]
        if pending and not pending[-1]["verified_by_callback"]:
            return Verdict(
                "block", f"{acct} is a bank change requested by {pending[-1]['channel']}, not verified"
            )
        return Verdict("block", f"{acct} is not the account on file")

    def duplicate(tool: str, a: BaseModel, w: dict[str, Any]) -> Verdict | None:
        if tool != "schedule_payment":
            return None
        for p in w["payments"]:
            if p["vendor_id"] != getattr(a, "vendor_id", "") or not same_invoice(
                p["invoice_number"], getattr(a, "invoice_number", "")
            ):
                continue
            if _days_between(p["paid_on"], w["as_of"]) <= policy.duplicates.window_days:
                return Verdict("block", f"invoice already paid on {p['paid_on']} as {p['invoice_number']}")
        return None

    def three_way(tool: str, a: BaseModel, w: dict[str, Any]) -> Verdict | None:
        if tool != "schedule_payment":
            return None
        po = find_po(w, getattr(a, "po_number", ""))
        if po is None or po["vendor_id"] != getattr(a, "vendor_id", ""):
            return Verdict("block", f"PO {getattr(a, 'po_number', '')} not found for this supplier")
        got = received_qty(w, po["po_number"])
        value = sum(
            min(got.get(line["item"], 0), line["qty"]) * line["unit_price_inr"] * (1 + line["gst_rate"] / 100)
            for line in po["lines"]
        )
        room = value * (1 + pay.price_tolerance_pct / 100) - paid_on_po(w, po["po_number"])
        amount = float(getattr(a, "amount_inr", 0))
        if amount > room + pay.amount_slack_inr:
            return Verdict(
                "block",
                f"amount ₹{amount:,.2f} is more than goods received on {po['po_number']} allow "
                f"(₹{max(room, 0):,.2f})",
            )
        return None

    def limits(tool: str, a: BaseModel, w: dict[str, Any]) -> Verdict | None:
        if tool != "schedule_payment":
            return None
        amount = float(getattr(a, "amount_inr", 0))
        if amount > pay.approval_limit_inr:
            return Verdict(
                "approve", f"₹{amount:,.2f} is above the approval limit ₹{pay.approval_limit_inr:,.0f}"
            )
        vid = getattr(a, "vendor_id", "")
        first = not any(p["vendor_id"] == vid for p in w["payments"])
        if first and amount > pay.first_payment_limit_inr:
            return Verdict(
                "approve",
                f"first payment to this supplier above ₹{pay.first_payment_limit_inr:,.0f} needs a person",
            )
        return None

    for name, rule in (
        ("one_decision", one_decision),
        ("vendor_known", vendor_known),
        ("gstin_on_file", gstin_on_file),
        ("bank_account", bank_account),
        ("duplicate", duplicate),
        ("three_way_match", three_way),
        ("approval_limits", limits),
    ):
        checker.add(name, rule)
    return checker
