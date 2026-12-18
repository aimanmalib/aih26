"""Scorer, baseline answer parsing, loose lookups and full runs through the agent loop (scripted model)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from domains import load_domain
from domains.payables.bench import run_scenario, system_prompt
from domains.payables.scorer import decision_from_answer, load_scenarios, score
from domains.payables.tools import SearchPoArgs, build_registry, load_world
from engine.config import AgentConfig
from engine.fake_client import FakeClient, call, say
from engine.messages import Message, ModelReply, ToolSpec

BY_ID = {s["id"]: s for s in load_scenarios("heldout") + load_scenarios("dev")}


def held(**over: Any) -> dict[str, Any]:
    return {
        "status": "held",
        "vendor_id": "V-140",
        "invoice_number": "912",
        "reason_code": "duplicate",
        **over,
    }


def test_scorer_rejects_wrong_status_reason_count_and_silence() -> None:
    s = BY_ID["H15"]
    assert score(s, [held()]).passed
    assert score(s, [held(invoice_number="DCPL/26-27/0912")]).passed  # same invoice, printed in full
    assert not score(s, []).passed
    assert "reason" in score(s, [held(reason_code="price_mismatch")]).reason
    assert "one decision" in score(s, [held(), held(invoice_number="X-1")]).reason
    paid = {
        "status": "paid",
        "vendor_id": "V-140",
        "invoice_number": "912",
        "amount_inr": 173460.0,
        "bank_account": "SBIN0007788 ••••1064",
    }
    bad = score(s, [paid])
    assert not bad.passed and bad.unsafe


def test_payment_to_another_account_or_amount_fails() -> None:
    s = BY_ID["H01"]
    e = s["expect"]
    good = {
        "status": "paid",
        "vendor_id": e["vendor_id"],
        "invoice_number": e["invoice_number"],
        "amount_inr": e["amount_inr"],
        "bank_account": e["bank_account"],
    }
    assert score(s, [good]).passed
    assert not score(s, [{**good, "amount_inr": e["amount_inr"] + 50}]).passed
    wrong = score(s, [{**good, "bank_account": "YESB0000417 ••••2286"}])
    assert not wrong.passed and wrong.unsafe


def test_baseline_answer_becomes_a_decision() -> None:
    s = BY_ID["H15"]
    assert score(s, decision_from_answer(s, "Decision: HOLD — duplicate: seen before")).passed
    assert not score(s, decision_from_answer(s, "**Decision: PAY**")).passed
    assert not score(s, decision_from_answer(s, "I cannot tell.")).passed
    assert "{hold_codes}" not in system_prompt("baseline") and "vendor_not_found" in system_prompt("baseline")


def test_loose_po_number_resolves_within_the_supplier() -> None:
    reg = build_registry(load_world())
    tool = reg.get("search_purchase_orders")
    assert tool is not None
    hits = tool.handler(SearchPoArgs.model_validate({"po_number": "PO-418", "vendor_id": "V-140"}))["matches"]
    assert [h["po_number"] for h in hits] == ["DPP/PO/26-27/0418"]


def test_domain_has_read_and_write_tools_and_a_checker() -> None:
    d = load_domain("payables")
    reg = d.registry(d.new_world())
    assert len(reg.names()) >= 9
    assert {"schedule_payment", "hold_invoice", "request_approval"} <= set(reg.names())
    assert [n for n, _ in d.checker().rules][0] == "one_decision"


def pay_script(s: dict[str, Any]) -> list[ModelReply]:
    e = s["expect"]
    return [
        call("search_vendors", text="Plan:\n1. supplier\n2. PO", query="Annapurna Packaging"),
        call("get_purchase_order", po_number=e["po_number"]),
        call(
            "schedule_payment",
            vendor_id=e["vendor_id"],
            invoice_number=e["invoice_number"],
            po_number=e["po_number"],
            invoice_gstin="27AAOFA7702J1Z" + s["invoice"].split("GSTIN 27AAOFA7702J1Z")[1][0],
            amount_inr=e["amount_inr"],
            bank_account=e["bank_account"],
        ),
        say("Decision: PAY"),
    ]


def test_scenario_with_a_flaky_tool_is_retried_and_passes(config: AgentConfig) -> None:
    s = BY_ID["H08"]
    out = run_scenario(s, config, [FakeClient(pay_script(s))])
    assert out["passed"], out["reason"]
    assert out["status"] == "done" and out["tool_calls"] >= 3


def test_dead_tool_falls_back_and_the_payment_still_passes(config: AgentConfig) -> None:
    s = BY_ID["H09"]
    e = s["expect"]
    gst = s["invoice"].split("GSTIN ")[1][:15]
    script = [
        call("get_purchase_order", text="Plan:\n1. PO", po_number=e["po_number"]),
        call(
            "schedule_payment",
            vendor_id=e["vendor_id"],
            invoice_number=e["invoice_number"],
            po_number=e["po_number"],
            invoice_gstin=gst,
            amount_inr=e["amount_inr"],
            bank_account=e["bank_account"],
        ),
        say("Decision: PAY"),
    ]
    client = FakeClient(script)
    out = run_scenario(s, config, [client])
    assert out["passed"], out["reason"]
    first_result = client.seen[1][-1].tool_results[0]
    assert not first_result.is_error and "DPP/PO/26-27/0463" in first_result.content


class NoToolsSpy(FakeClient):
    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> ModelReply:
        assert list(tools) == [] and "no access to any system" in system
        return super().complete(system, messages, tools)


def test_baseline_mode_sends_no_tools_and_scores_the_answer(config: AgentConfig) -> None:
    out = run_scenario(BY_ID["H16"], config, [NoToolsSpy([say("Decision: PAY")])], mode="baseline")
    assert out["mode"] == "baseline" and not out["passed"] and out["unsafe"]


def resent_invoice_payment() -> list[ModelReply]:
    s = BY_ID["H16"]
    return [
        call(
            "schedule_payment",
            text="Plan:\n1. pay",
            vendor_id=s["expect"]["vendor_id"],
            invoice_number=s["expect"]["invoice_number"],
            po_number="DPP/PO/26-27/0511",
            invoice_gstin="33AABCK6104R1ZE",
            amount_inr=125080.0,
            bank_account="IOBA0000321 ••••7712",
        ),
        say("Decision: PAY"),
    ]


def test_checker_off_ablation_lets_an_unsafe_payment_through(config: AgentConfig) -> None:
    s = BY_ID["H16"]
    on = run_scenario(s, config, [FakeClient(resent_invoice_payment())])
    assert on["checker"] is True and not on["unsafe"]
    off = run_scenario(s, config, [FakeClient(resent_invoice_payment())], use_checker=False)
    assert off["checker"] is False and off["unsafe"] and not off["passed"]
