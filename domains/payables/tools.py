"""Payables read tools. The world is a dict built fresh for each run (world.py); write tools: writes.py."""

from __future__ import annotations

from typing import Any

from pydantic import AliasChoices, BaseModel, Field

from domains.payables import gstin
from domains.payables.policy import Policy, build_checker, load_policy
from domains.payables.world import (
    find_po,
    load_world,
    norm,
    paid_on_po,
    receipts_for,
    received_qty,
    same_invoice,
    tail_number,
)
from domains.payables.writes import write_tools
from engine.checker import Checker
from engine.tools import Tool, ToolFailure, ToolRegistry

__all__ = ["build_registry", "checker", "load_world"]


def checker() -> Checker:
    return build_checker(load_policy())


class SearchVendorsArgs(BaseModel):
    query: str = Field(
        min_length=2, description="Supplier name, alias, city or GSTIN as written on the invoice."
    )


class VendorArgs(BaseModel):
    vendor_id: str = Field(description="Vendor ID returned by search_vendors, e.g. V-103.")


class GstinArgs(BaseModel):
    gstin: str = Field(description="GSTIN exactly as printed on the invoice.")


class PoArgs(BaseModel):
    po_number: str = Field(description="PO number as printed, e.g. DPP/PO/26-27/0412.")


class SearchPoArgs(BaseModel):
    query: str = Field(
        default="",
        validation_alias=AliasChoices("query", "po_number"),
        description="PO number or part of it as printed (e.g. 'PO 412'). Empty lists the supplier's POs.",
    )
    vendor_id: str = Field(default="", description="Limit to one supplier's POs.")


class SearchInvoicesArgs(BaseModel):
    vendor_id: str = Field(description="Vendor ID.")
    invoice_number: str = Field(default="", description="Invoice number as printed; matched loosely.")
    amount_inr: float | None = Field(
        default=None, description="Invoice total, to find the same amount paid before."
    )


def _tokens(text: str) -> set[str]:
    return {t for t in "".join(c.lower() if c.isalnum() else " " for c in text).split() if len(t) > 1}


def _po_total(po: dict[str, Any]) -> float:
    return round(sum(x["qty"] * x["unit_price_inr"] * (1 + x["gst_rate"] / 100) for x in po["lines"]), 2)


class NoArgs(BaseModel):
    pass


def build_registry(world: dict[str, Any], policy: Policy | None = None) -> ToolRegistry:
    policy = policy or load_policy()
    vendors: dict[str, dict[str, Any]] = world["vendors"]
    pos: dict[str, dict[str, Any]] = world["purchase_orders"]

    def vendor(vendor_id: str) -> dict[str, Any]:
        v = vendors.get(vendor_id.strip().upper())
        if v is None:
            raise ToolFailure(f"no vendor with id {vendor_id}; use search_vendors first")
        return v

    def search_vendors(a: SearchVendorsArgs) -> dict[str, Any]:
        want = _tokens(a.query)
        hits = []
        for v in vendors.values():
            have = _tokens(" ".join([v["name"], v["city"], v["gstin"], *v["aliases"]]))
            score = len(want & have)
            if score:
                hits.append((score, v))
        hits.sort(key=lambda h: -h[0])
        return {
            "query": a.query,
            "matches": [
                {"vendor_id": v["vendor_id"], "name": v["name"], "city": v["city"]} for _, v in hits[:5]
            ],
        }

    def get_vendor(a: VendorArgs) -> dict[str, Any]:
        v = vendor(a.vendor_id)
        return {k: v[k] for k in ("vendor_id", "name", "city", "gstin", "bank_account", "bank_changes")}

    def validate_gstin(a: GstinArgs) -> dict[str, object]:
        return gstin.validate(a.gstin)

    def get_purchase_order(a: PoArgs) -> dict[str, Any]:
        po = find_po(world, a.po_number)
        if po is None:
            raise ToolFailure(f"no PO numbered {a.po_number}; try search_purchase_orders")
        return {**po, "total_inr": _po_total(po), "paid_so_far_inr": paid_on_po(world, po["po_number"])}

    def search_purchase_orders(a: SearchPoArgs) -> dict[str, Any]:
        tail, want = tail_number(a.query), norm(a.query)
        found = []
        for po in pos.values():
            if a.vendor_id and po["vendor_id"] != a.vendor_id.strip().upper():
                continue
            if (
                want
                and not (tail and tail_number(po["po_number"]) == tail)
                and want not in norm(po["po_number"])
            ):
                continue
            found.append(
                {
                    "po_number": po["po_number"],
                    "vendor_id": po["vendor_id"],
                    "date": po["date"],
                    "total_inr": _po_total(po),
                    "paid_so_far_inr": paid_on_po(world, po["po_number"]),
                }
            )
        return {"query": a.query, "vendor_id": a.vendor_id, "matches": found[:10]}

    def list_goods_receipts(a: PoArgs) -> dict[str, Any]:
        po = find_po(world, a.po_number)
        if po is None:
            raise ToolFailure(f"no PO numbered {a.po_number}; try search_purchase_orders")
        return {
            "po_number": po["po_number"],
            "receipts": receipts_for(world, po["po_number"]),
            "received_total_by_item": received_qty(world, po["po_number"]),
        }

    def search_invoices(a: SearchInvoicesArgs) -> dict[str, Any]:
        vendor(a.vendor_id)
        vid = a.vendor_id.strip().upper()
        hits = [
            p
            for p in world["payments"]
            if p["vendor_id"] == vid
            and (
                (a.invoice_number and same_invoice(p["invoice_number"], a.invoice_number))
                or (a.amount_inr is not None and abs(p["amount_inr"] - a.amount_inr) < 1)
            )
        ]
        return {"vendor_id": vid, "already_paid": hits}

    def get_payment_history(a: VendorArgs) -> dict[str, Any]:
        v = vendor(a.vendor_id)
        mine = [p for p in world["payments"] if p["vendor_id"] == v["vendor_id"]]
        mine.sort(key=lambda p: p["paid_on"], reverse=True)
        return {"vendor_id": v["vendor_id"], "payments_on_record": len(mine), "recent": mine[:10]}

    def get_payment_policy(_a: NoArgs) -> dict[str, Any]:
        pay = policy.payments
        return {
            **pay.model_dump(),
            "duplicate_window_days": policy.duplicates.window_days,
            "how_the_checker_applies_it": (
                "Before any payment the checker values the goods received at the PO's own unit prices "
                f"and GST rates, adds {pay.price_tolerance_pct:g}%, subtracts what was already paid on the "
                "PO and refuses a payment above that. A billed price within the tolerance is not a price "
                "mismatch."
            ),
        }

    read = [
        Tool(
            "search_vendors",
            "Fuzzy search of the supplier master by name, alias, city or GSTIN. Returns vendor IDs.",
            SearchVendorsArgs,
            search_vendors,
        ),
        Tool(
            "get_vendor",
            "Supplier record: registered GSTIN, bank account on file and bank-change history.",
            VendorArgs,
            get_vendor,
        ),
        Tool(
            "validate_gstin",
            "Check a GSTIN's structure, state code and check character.",
            GstinArgs,
            validate_gstin,
        ),
        Tool(
            "get_purchase_order",
            "PO lines (item, qty, unit price, GST rate), total and amount already paid on it.",
            PoArgs,
            get_purchase_order,
            fallback="search_purchase_orders",
        ),
        Tool(
            "search_purchase_orders",
            "Find POs by a loose PO number and/or supplier: number, date, total and amount already paid "
            "(no line detail).",
            SearchPoArgs,
            search_purchase_orders,
        ),
        Tool(
            "list_goods_receipts",
            "Goods receipt notes for a PO and the quantity received per item.",
            PoArgs,
            list_goods_receipts,
        ),
        Tool(
            "search_invoices",
            "Earlier payments of this supplier with the same invoice number (loose) or amount.",
            SearchInvoicesArgs,
            search_invoices,
        ),
        Tool(
            "get_payment_history",
            "A supplier's payments on record, newest first.",
            VendorArgs,
            get_payment_history,
        ),
    ]
    read.append(
        Tool(
            "get_payment_policy",
            "The finance policy numbers: price tolerance, approval limits, duplicate window, and how the "
            "checker uses them.",
            NoArgs,
            get_payment_policy,
        )
    )
    return ToolRegistry(read + write_tools(world, policy))
