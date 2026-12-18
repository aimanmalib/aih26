"""Payables read tools and the GSTIN check character."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from domains import load_domain
from domains.payables import gstin
from domains.payables.policy import load_policy
from domains.payables.scorer import load_scenarios
from domains.payables.tools import (
    GstinArgs,
    NoArgs,
    SearchPoArgs,
    SearchVendorsArgs,
    VendorArgs,
    build_registry,
    load_world,
)
from domains.payables.world import find_po
from engine.tools import ToolFailure

WEB = Path(__file__).resolve().parent.parent / "web"


@pytest.mark.parametrize("value", ["27AAPFU0939F1ZV", "29AAGCB7383J1Z4"])
def test_published_sample_gstins_are_valid(value: str) -> None:
    assert gstin.validate(value)["valid"] is True


def test_broken_check_character_and_structure_are_caught() -> None:
    bad = gstin.validate("27AAPFU0939F1ZK")
    assert bad["valid"] is False and "expected V" in str(bad["reason"])
    assert gstin.validate("27AAPFU0939")["valid"] is False
    assert "state code" in str(gstin.validate("99AAPFU0939F1ZV")["reason"])


def test_every_supplier_on_file_has_a_valid_gstin() -> None:
    for v in load_world()["vendors"].values():
        assert gstin.validate(v["gstin"])["valid"], v["vendor_id"]


def test_loose_supplier_names_resolve_by_search() -> None:
    world = load_world()
    reg = build_registry(world)
    search = reg.get("search_vendors")
    assert search is not None
    vendor_id = next(iter(world["vendors"]))
    alias = world["vendors"][vendor_id]["aliases"][0]
    hits = search.handler(SearchVendorsArgs(query=alias))["matches"]
    assert hits[0]["vendor_id"] == vendor_id


def test_unknown_vendor_is_a_tool_failure_the_model_sees() -> None:
    reg = build_registry(load_world())
    tool = reg.get("get_vendor")
    assert tool is not None
    with pytest.raises(ToolFailure):
        tool.handler(VendorArgs(vendor_id="V-000"))
    assert reg.get("validate_gstin") is not None
    assert GstinArgs(gstin="x").gstin == "x"


def test_domain_loads_prompt_examples_and_tools() -> None:
    d = load_domain("payables")
    assert "Decision:" in d.system_prompt
    assert {"search_vendors", "get_vendor", "validate_gstin"} <= set(d.registry(d.new_world()).names())
    with pytest.raises(ValueError):
        load_domain("nope")


def test_ui_text_keys_match_in_both_languages_and_cover_the_page() -> None:
    en = json.loads((WEB / "i18n" / "en.json").read_text(encoding="utf-8"))
    ms = json.loads((WEB / "i18n" / "ms.json").read_text(encoding="utf-8"))
    assert set(en) == set(ms)
    page = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    used = set(re.findall(r'data-i18n="([\w.]+)"', page)) | set(
        re.findall(r'data-i18n-attr="\w+:([\w.]+)"', page)
    )
    plural = set(re.findall(r'\btn\("([\w.]+)"', script))
    used |= set(re.findall(r'"((?:input|error|result|trace)\.[\w]+)"', script)) - plural
    used |= {f"{key}.{form}" for key in plural for form in ("one", "other")}
    assert used <= set(en), used - set(en)


def test_every_run_status_has_a_label_in_both_languages() -> None:
    from typing import get_args

    from engine.loop import Status

    for code in ("en", "ms"):
        words = json.loads((WEB / "i18n" / f"{code}.json").read_text(encoding="utf-8"))
        missing = {f"status.{s}" for s in (*get_args(Status), "error")} - set(words)
        assert not missing, (code, missing)


def test_policy_tool_reports_the_numbers_the_checker_uses() -> None:
    tool = build_registry(load_world()).get("get_payment_policy")
    assert tool is not None
    got = tool.handler(NoArgs())
    pay = load_policy().payments
    assert got["price_tolerance_pct"] == pay.price_tolerance_pct
    assert got["approval_limit_inr"] == pay.approval_limit_inr
    assert f"{pay.price_tolerance_pct:g}%" in got["how_the_checker_applies_it"]


def test_po_search_fallback_shows_total_and_amount_paid_so_far() -> None:
    tool = build_registry(load_world()).get("search_purchase_orders")
    assert tool is not None
    hits = tool.handler(SearchPoArgs.model_validate({"vendor_id": "V-140"}))["matches"]
    assert hits and all({"total_inr", "paid_so_far_inr"} <= set(h) for h in hits)
    assert all("lines" not in h for h in hits)  # the fallback stays a header search


def test_scenarios_with_their_own_po_leave_the_frozen_world_alone() -> None:
    own = [s for s in load_scenarios("dev") if s["world_patch"].get("add_purchase_orders")]
    assert own
    base = load_world()
    for s in own:
        number = s["world_patch"]["add_purchase_orders"][0]["po_number"]
        assert find_po(base, number) is None
        patched = load_world(s["world_patch"])
        assert find_po(patched, number) is not None
