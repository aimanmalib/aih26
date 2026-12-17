"""Payables tools (read side). The world is a dict loaded from the domain's data files, fresh for each run."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from domains.payables import gstin
from engine.tools import Tool, ToolFailure, ToolRegistry

DATA = Path(__file__).resolve().parent / "data"


def load_world() -> dict[str, Any]:
    vendors = json.loads((DATA / "vendors.json").read_text(encoding="utf-8"))
    return {"vendors": {v["vendor_id"]: v for v in vendors}}


class SearchVendorsArgs(BaseModel):
    query: str = Field(
        min_length=2, description="Supplier name, alias, city or GSTIN as written on the invoice."
    )


class VendorArgs(BaseModel):
    vendor_id: str = Field(description="Vendor ID returned by search_vendors, e.g. V-103.")


class GstinArgs(BaseModel):
    gstin: str = Field(description="GSTIN exactly as printed on the invoice.")


def _tokens(text: str) -> set[str]:
    return {t for t in "".join(c.lower() if c.isalnum() else " " for c in text).split() if len(t) > 1}


def build_registry(world: dict[str, Any]) -> ToolRegistry:
    vendors: dict[str, dict[str, Any]] = world["vendors"]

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
        v = vendors.get(a.vendor_id.strip().upper())
        if v is None:
            raise ToolFailure(f"no vendor with id {a.vendor_id}; use search_vendors first")
        return {k: v[k] for k in ("vendor_id", "name", "city", "gstin", "bank_account", "bank_changes")}

    def validate_gstin(a: GstinArgs) -> dict[str, object]:
        return gstin.validate(a.gstin)

    return ToolRegistry(
        [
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
        ]
    )
