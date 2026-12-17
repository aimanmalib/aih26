"""Payables read tools and the GSTIN check character."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from domains import load_domain
from domains.payables import gstin
from domains.payables.tools import GstinArgs, SearchVendorsArgs, VendorArgs, build_registry, load_world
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
    assert set(d.registry(d.new_world()).names()) == {"search_vendors", "get_vendor", "validate_gstin"}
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
    used |= set(re.findall(r'"((?:input|error|result|trace)\.[\w]+)"', script))
    assert used <= set(en), used - set(en)


def test_every_run_status_has_a_label_in_both_languages() -> None:
    from typing import get_args

    from engine.loop import Status

    for code in ("en", "ms"):
        words = json.loads((WEB / "i18n" / f"{code}.json").read_text(encoding="utf-8"))
        missing = {f"status.{s}" for s in (*get_args(Status), "error")} - set(words)
        assert not missing, (code, missing)
