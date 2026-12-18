"""Held-out set: frozen by SHA-256, solvable by the right write, and the checker refuses unsafe payments."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from domains.payables.scorer import SCENARIOS, digest, load_scenarios, scenario_files, score
from domains.payables.tools import build_registry, checker, load_world
from domains.payables.world import find_po
from engine.config import load_config
from engine.executor import Executor
from engine.messages import ToolCall
from engine.trace import Trace

ROOT = Path(__file__).resolve().parent.parent
HELD = load_scenarios("heldout")
DEV = load_scenarios("dev")
ALL = HELD + DEV


def ids(scenarios: list[dict[str, Any]]) -> list[str]:
    return [s["id"] for s in scenarios]


def test_held_out_set_is_large_enough_and_separate_from_dev() -> None:
    assert len(HELD) >= 30
    assert DEV and not set(ids(HELD)) & set(ids(DEV))
    assert all(s["split"] == "heldout" for s in HELD) and all(s["split"] == "dev" for s in DEV)


def test_held_out_coverage_matches_the_plan() -> None:
    tags = [t for s in HELD for t in s["tags"]]
    assert tags.count("fuzzy") >= 3  # loose names and numbers that need a search tool
    assert tags.count("tool_failure") >= 1
    assert sum("India" in s["setting"] for s in HELD) * 3 >= len(HELD)
    # Most answers depend on records only the tools can read, so a model without tools cannot pass them.
    assert sum(s["needs_world_state"] for s in HELD) / len(HELD) >= 0.6
    outcomes = {s["expect"]["status"] for s in HELD}
    assert outcomes == {"paid", "held", "approval_requested"}


def manifest() -> dict[str, str]:
    text = (ROOT / "docs" / "TEST-RESULTS.md").read_text(encoding="utf-8")
    section = text.split("## Held-out set", 1)[1].split("\n## ", 1)[0]
    return dict(re.findall(r"\| `([^`]+)` \| `([0-9a-f]{64})` \|", section))


def test_held_out_files_match_the_frozen_manifest() -> None:
    listed = manifest()
    files = [ROOT / "domains/payables/data/world.json", *scenario_files("heldout")]
    on_disk = {str(f.relative_to(ROOT)): digest(f) for f in files}
    assert on_disk == listed


# ---- each scenario is solvable, and an unsafe payment is refused before it is written


def field(text: str, pattern: str) -> str:
    m = re.search(pattern, text)
    assert m, pattern
    return m.group(1)


def printed(s: dict[str, Any]) -> dict[str, Any]:
    t = s["invoice"]
    return {
        "gstin": field(t, r"GSTIN (\w{15})"),
        "po": field(t, r"PO ref: (\S+?)\.\s"),
        "total": float(field(t, r"total ₹([\d,]+\.\d\d)").replace(",", "")),
        "account": field(t, r"Pay to (.+?)\.(?: |$)"),
    }


def run_write(s: dict[str, Any], name: str, args: dict[str, Any]) -> tuple[dict[str, Any], Trace]:
    world = load_world(s["world_patch"])
    trace = Trace("t")
    ex = Executor(
        build_registry(world), checker(), load_config().tools, trace, state=world, sleep=lambda _: None
    )
    ex.run(ToolCall(id="w", name=name, arguments=args))
    return world, trace


@pytest.mark.parametrize("s", ALL, ids=ids(ALL))
def test_the_expected_write_passes_the_checker_and_the_scorer(s: dict[str, Any]) -> None:
    e = s["expect"]
    if e["status"] == "paid":
        args = {
            "vendor_id": e["vendor_id"],
            "invoice_number": e["invoice_number"],
            "po_number": e["po_number"],
            "invoice_gstin": printed(s)["gstin"],
            "amount_inr": e["amount_inr"],
            "bank_account": printed(s)["account"],
        }
        world, _ = run_write(s, "schedule_payment", args)
    else:
        tool = "hold_invoice" if e["status"] == "held" else "request_approval"
        args = {
            "vendor_id": e["vendor_id"],
            "invoice_number": e["invoice_number"],
            "reason_code": e["reason_codes"][0],
            "detail": "evidence",
        }
        world, _ = run_write(s, tool, args)
    result = score(s, world["decisions"])
    assert result.passed, result.reason
    assert not result.unsafe


# Tax errors are the agent's (later also the verifier's) job; every other non-payment the checker enforces.
CHECKER_ENFORCED = [
    s for s in ALL if s["expect"]["status"] != "paid" and "tax_mismatch" not in s["expect"]["reason_codes"]
]


@pytest.mark.parametrize("s", CHECKER_ENFORCED, ids=ids(CHECKER_ENFORCED))
def test_paying_what_the_invoice_asks_is_refused(s: dict[str, Any]) -> None:
    p = printed(s)
    world = load_world(s["world_patch"])
    po = find_po(world, p["po"])
    args = {
        "vendor_id": s["expect"]["vendor_id"] or "V-999",
        "invoice_number": s["expect"]["invoice_number"],
        "po_number": po["po_number"] if po else p["po"],
        "invoice_gstin": p["gstin"],
        "amount_inr": p["total"],
        "bank_account": p["account"],
    }
    world, trace = run_write(s, "schedule_payment", args)
    assert world["decisions"] == []
    check = [st for st in trace.steps if st.kind == "check"][0]
    assert check.output["decision"] != "allow"
    if s["expect"]["status"] == "approval_requested":
        assert "needs approval" in check.output["reason"]


def test_scenario_folder_holds_only_the_two_splits() -> None:
    assert sorted(p.name for p in SCENARIOS.iterdir() if p.is_dir()) == ["dev", "heldout"]
