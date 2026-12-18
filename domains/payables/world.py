"""The payables world: a plain dict built fresh for each run from `data/world.json` plus a scenario's patch.

Collections: vendors (by ID), purchase_orders (by PO number), goods_receipts (list), payments (list, earlier
runs), decisions (list, written by this run's write tools). The scorer reads `decisions` after the run.
"""

from __future__ import annotations

import copy
import json
import re
from functools import cache
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parent / "data"


@cache
def _base() -> dict[str, Any]:
    raw = json.loads((DATA / "world.json").read_text(encoding="utf-8"))
    return {
        "as_of": raw["as_of"],
        "buyer": raw["buyer"],
        "vendors": {v["vendor_id"]: v for v in raw["vendors"]},
        "purchase_orders": {p["po_number"]: p for p in raw["purchase_orders"]},
        "goods_receipts": raw["goods_receipts"],
        "payments": raw["payments"],
    }


def load_world(patch: dict[str, Any] | None = None) -> dict[str, Any]:
    """A deep copy of the base world with the patch applied. Runs never share or change the base."""
    world = copy.deepcopy(_base())
    world["decisions"] = []
    if patch:
        apply_patch(world, patch)
    return world


def apply_patch(world: dict[str, Any], patch: dict[str, Any]) -> None:
    """`add_vendors`, `add_purchase_orders`, `add_goods_receipts`, `add_payments` append records;
    `set_vendor` maps a vendor ID to fields that replace the stored ones; `remove_goods_receipts` drops
    receipts by GRN number."""
    for v in patch.get("add_vendors", []):
        world["vendors"][v["vendor_id"]] = v
    for p in patch.get("add_purchase_orders", []):
        world["purchase_orders"][p["po_number"]] = p
    world["goods_receipts"].extend(patch.get("add_goods_receipts", []))
    world["payments"].extend(patch.get("add_payments", []))
    gone = set(patch.get("remove_goods_receipts", []))
    if gone:
        world["goods_receipts"] = [g for g in world["goods_receipts"] if g["grn_number"] not in gone]
    for vid, fields in patch.get("set_vendor", {}).items():
        world["vendors"][vid].update(fields)


_SPLIT = re.compile(r"[^0-9A-Z]+")


def norm(text: str) -> str:
    """Invoice and PO numbers compared without case, spaces or punctuation."""
    return _SPLIT.sub("", text.upper())


def tail_number(text: str) -> str:
    """The last group of digits, without leading zeros: 'SAC/26-27/01004' -> '1004'."""
    groups = re.findall(r"\d+", text)
    return groups[-1].lstrip("0") or "0" if groups else ""


def same_invoice(a: str, b: str) -> bool:
    """Same invoice number as printed differently: equal when normalised, or one is the other's
    trailing number ('1004' and 'SAC/26-27/1004')."""
    na, nb = norm(a), norm(b)
    if na == nb:
        return True
    ta, tb = tail_number(a), tail_number(b)
    if not ta or ta != tb:
        return False
    return na.isdigit() or nb.isdigit()


def receipts_for(world: dict[str, Any], po_number: str) -> list[dict[str, Any]]:
    return [g for g in world["goods_receipts"] if g["po_number"] == po_number]


def received_qty(world: dict[str, Any], po_number: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for g in receipts_for(world, po_number):
        for line in g["lines"]:
            out[line["item"]] = out.get(line["item"], 0) + line["qty"]
    return out


def paid_on_po(world: dict[str, Any], po_number: str) -> float:
    earlier = sum(p["amount_inr"] for p in world["payments"] if p.get("po_number") == po_number)
    now = sum(
        d["amount_inr"]
        for d in world["decisions"]
        if d["status"] == "paid" and d.get("po_number") == po_number
    )
    return round(earlier + now, 2)


def find_po(world: dict[str, Any], po_number: str) -> dict[str, Any] | None:
    pos: dict[str, dict[str, Any]] = world["purchase_orders"]
    if po_number in pos:
        return pos[po_number]
    want = norm(po_number)
    for p in pos.values():
        if norm(p["po_number"]) == want:
            return p
    return None
