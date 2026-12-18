"""Three roles on payables with scripted models: separate contexts, plan revision, verifier undo."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from domains import load_domain
from domains.payables.tools import load_world
from engine.config import AgentConfig, MemorySettings
from engine.crew import parse_verdict
from engine.executor import FaultPlan
from engine.fake_client import FakeClient, call, say
from engine.memory import MemoryStore
from engine.messages import Message, ModelReply

KAVERI = (
    "Tax invoice KBPL/26-27/0418 dated 15-12-2026 from Kaveri Bearings, Coimbatore. GSTIN 33AABCK6104R1ZE. "
    "PO ref: DPP/PO/26-27/0425. Total 1,00,064.00. Pay to IOBA0000321 ••••7712."
)
PAY = call(
    "schedule_payment",
    vendor_id="V-122",
    invoice_number="KBPL/26-27/0418",
    po_number="DPP/PO/26-27/0425",
    invoice_gstin="33AABCK6104R1ZE",
    amount_inr=100064.0,
    bank_account="IOBA0000321 ••••7712",
)
PLAN = "Plan:\n1. search_vendors for the supplier\n2. validate_gstin\n3. compare the bank account"


def hold(code: str) -> ModelReply:
    return call(
        "hold_invoice",
        vendor_id="V-122",
        invoice_number="KBPL/26-27/0418",
        reason_code=code,
        detail="evidence from the tools",
    )


def memory(tmp_path: Path, enabled: bool = True) -> MemoryStore:
    return MemoryStore(MemorySettings(enabled=enabled, path=str(tmp_path / "memory.json")))


def crew_for(world: dict[str, Any], config: AgentConfig, clients: dict[str, Any], mem: MemoryStore) -> Any:
    return load_domain("payables").crew(world, config, clients, mem)


def roles(
    executor: Sequence[ModelReply] | Any, verifier: Sequence[ModelReply], plan: str = PLAN
) -> dict[str, list[FakeClient]]:
    return {
        "planner": [FakeClient([say(plan)], name="planner")],
        "executor": [FakeClient(executor, name="executor")],
        "verifier": [FakeClient(verifier, name="verifier")],
    }


def test_three_roles_have_separate_tools_and_context(config: AgentConfig, tmp_path: Path) -> None:
    world = load_world()
    clients = roles(
        [call("search_vendors", query="Kaveri Bearings"), hold("price_mismatch"), say("Decision: HOLD")],
        [call("get_vendor", vendor_id="V-122"), say("Verdict: CONFIRM")],
    )
    result = crew_for(world, config, clients, memory(tmp_path)).run(KAVERI, state=world)

    assert result.status == "done" and result.verdict == "confirmed"
    model_roles = [s.role for s in result.trace.steps if s.kind == "model"]
    assert model_roles == ["planner", "executor", "executor", "executor", "verifier", "verifier"]
    tool_roles = {s.role for s in result.trace.steps if s.kind == "tool"}
    assert tool_roles == {"executor", "verifier"}  # the planner has no tools
    first_plan = next(s for s in result.trace.steps if s.kind == "plan")
    assert first_plan.role == "planner" and len(first_plan.output["steps"]) == 3
    # The executor works from the planner's plan; the verifier sees the recorded decision, not the reasoning.
    brief = clients["executor"][0].seen[0][0].text
    assert "Plan from the planner:" in brief and "validate_gstin" in brief
    review = clients["verifier"][0].seen[0]
    assert "Decision staged by the executor" in review[0].text and "price_mismatch" in review[0].text
    assert "Plan from the planner" not in review[0].text
    assert [s.kind for s in result.trace.steps][-1] == "final"
    assert sum(1 for s in result.trace.steps if s.kind == "final") == 1


def test_verifier_cannot_write(config: AgentConfig, tmp_path: Path) -> None:
    world = load_world()
    clients = roles(
        [hold("duplicate"), say("Decision: HOLD")], [hold("bank_mismatch"), say("Verdict: CONFIRM")]
    )
    result = crew_for(world, config, clients, memory(tmp_path)).run(KAVERI, state=world)
    refused = [s for s in result.trace.steps if s.role == "verifier" and s.kind == "tool"]
    assert refused and refused[0].error == "unknown tool"
    assert [d["reason_code"] for d in world["decisions"]] == ["duplicate"]


def test_verifier_sees_the_records_without_the_staged_payment(config: AgentConfig, tmp_path: Path) -> None:
    world = load_world()
    clients = roles(
        [PAY, say("Decision: PAY")],
        [call("get_purchase_order", po_number="DPP/PO/26-27/0425"), say("Verdict: CONFIRM")],
    )
    result = crew_for(world, config, clients, memory(tmp_path)).run(KAVERI, state=world)
    seen = next(s for s in result.trace.steps if s.role == "verifier" and s.kind == "tool")
    assert seen.output["paid_so_far_inr"] == 0  # the payment under review is not counted as paid
    assert [d["status"] for d in world["decisions"]] == ["paid"]  # confirmed, so it is put back


def test_failed_tool_prompts_a_plan_revision(config: AgentConfig, tmp_path: Path) -> None:
    world = load_world()

    def executor(messages: Sequence[Message]) -> ModelReply:
        turn = sum(1 for m in messages if m.role == "assistant")
        if turn == 0:
            return call("validate_gstin", gstin="33AABCK6104R1ZE")
        if turn == 1:
            assert messages[-1].text.startswith("A tool failed.")
            assert "Current plan (revision 1)" in messages[-1].text
            return call(
                "update_plan",
                why="the GSTIN service is down",
                steps=[
                    {"text": "search_vendors for the supplier", "status": "done"},
                    {"text": "validate_gstin", "status": "dropped"},
                    {"text": "compare the invoice GSTIN with get_vendor", "status": "todo"},
                    {"text": "compare the bank account", "status": "todo"},
                ],
            )
        if turn == 2:
            assert "Current plan (revision 2)" in messages[-1].text
            assert not messages[-1].text.startswith("A tool failed.")
            return call("get_vendor", vendor_id="V-122")
        if turn == 3:
            return hold("gstin_mismatch")
        return say("Decision: HOLD")

    clients = roles(executor, [say("Verdict: CONFIRM")])
    result = crew_for(world, config, clients, memory(tmp_path)).run(
        KAVERI, state=world, faults=FaultPlan(down={"validate_gstin"})
    )
    plans = [s for s in result.trace.steps if s.kind == "plan"]
    assert [p.role for p in plans] == ["planner", "executor"]
    assert plans[1].output["why"] == "the GSTIN service is down"
    assert result.plan_revisions == 2 and result.verdict == "confirmed"


def test_rejection_undoes_the_decision_and_the_executor_tries_again(
    config: AgentConfig, tmp_path: Path
) -> None:
    world = load_world()
    clients = roles(
        [hold("price_mismatch"), say("Decision: HOLD"), hold("bank_mismatch"), say("Decision: HOLD")],
        [say("Verdict: REJECT — the price matches; the bank account differs"), say("Verdict: CONFIRM")],
    )
    result = crew_for(world, config, clients, memory(tmp_path)).run(KAVERI, state=world)
    assert result.verdict == "confirmed" and result.revisions == 1
    assert [d["reason_code"] for d in world["decisions"]] == ["bank_mismatch"]
    assert "undo" in result.trace.kinds()
    second_brief = clients["executor"][0].seen[2][0].text
    assert "verifier rejected" in second_brief and "bank account differs" in second_brief


def test_disagreement_after_last_revision_goes_to_a_person(config: AgentConfig, tmp_path: Path) -> None:
    cfg = config.model_copy(deep=True)
    cfg.crew.max_revisions = 0
    world = load_world()
    clients = roles([hold("price_mismatch"), say("Decision: HOLD")], [say("No verdict here.")])
    result = crew_for(world, cfg, clients, memory(tmp_path)).run(KAVERI, state=world)
    assert result.verdict == "escalated"
    assert [(d["status"], d["reason_code"], d["vendor_id"]) for d in world["decisions"]] == [
        ("approval_requested", "other", "V-122")
    ]


def test_memory_from_the_first_run_reaches_the_second(config: AgentConfig, tmp_path: Path) -> None:
    mem = memory(tmp_path)
    world = load_world()
    first = roles([hold("bank_mismatch"), say("Decision: HOLD")], [say("Verdict: CONFIRM")])
    one = crew_for(world, config, first, mem).run(KAVERI, state=world)
    assert one.recalled == []
    assert "KBPL/26-27/0418" in mem.notes()[0].text and "bank_mismatch" in mem.notes()[0].text

    world2 = load_world()
    second = roles([hold("bank_mismatch"), say("Decision: HOLD")], [say("Verdict: CONFIRM")])
    two = crew_for(world2, config, second, mem).run(KAVERI, state=world2)
    assert len(two.recalled) == 1
    assert "From memory" in second["planner"][0].seen[0][0].text
    assert "bank_mismatch" in second["executor"][0].seen[0][0].text
    recall = next(s for s in two.trace.steps if s.kind == "memory")
    assert recall.role == "planner" and recall.name == "recall" and len(recall.output) == 1


def test_memory_off_recalls_and_stores_nothing(config: AgentConfig, tmp_path: Path) -> None:
    mem = memory(tmp_path, enabled=False)
    for _ in range(2):
        world = load_world()
        clients = roles([hold("bank_mismatch"), say("Decision: HOLD")], [say("Verdict: CONFIRM")])
        result = crew_for(world, config, clients, mem).run(KAVERI, state=world)
        assert result.recalled == []
        assert "From memory" not in clients["planner"][0].seen[0][0].text
    assert not (tmp_path / "memory.json").exists()


def test_parse_verdict() -> None:
    assert parse_verdict("checked.\n**Verdict: CONFIRM**") == (True, "")
    assert parse_verdict("Verdict: REJECT — wrong code")[0] is False
    assert parse_verdict("Verdict: REJECT — x\nVerdict: CONFIRM") == (True, "")
    assert parse_verdict("looks fine") == (False, "the verifier gave no verdict")


def test_decision_cut_short_by_a_limit_goes_to_a_person_not_the_records(
    config: AgentConfig, tmp_path: Path
) -> None:
    cfg = config.model_copy(deep=True)
    cfg.limits.max_steps = 3
    world = load_world()

    def executor(messages: Sequence[Message]) -> ModelReply:
        if sum(1 for m in messages if m.role == "assistant") == 0:
            return PAY
        return call("search_vendors", query="Kaveri Bearings")  # never finishes

    clients = roles(executor, [say("Verdict: CONFIRM")])
    result = crew_for(world, cfg, clients, memory(tmp_path)).run(KAVERI, state=world)
    assert result.status == "max_steps" and result.verdict == "escalated"
    assert [d["status"] for d in world["decisions"]] == ["approval_requested"]
    assert "executor stopped before verification" in world["decisions"][0]["detail"]
    assert clients["verifier"][0].seen == []  # nothing was confirmed on its behalf
    assert "escalate" in result.trace.kinds()


def test_verifier_off_keeps_the_executor_decision_unchecked(config: AgentConfig, tmp_path: Path) -> None:
    """Score-card ablation: with the verifier off, no verifier model call is made and the decision stands."""
    world = load_world()
    off = config.model_copy(update={"crew": config.crew.model_copy(update={"verifier": False})})
    clients = roles([hold("price_mismatch"), say("Decision: HOLD")], [])
    result = crew_for(world, off, clients, memory(tmp_path, enabled=False)).run(KAVERI, state=world)

    assert result.verdict == "off"
    assert [s.role for s in result.trace.steps if s.kind == "model"] == ["planner", "executor", "executor"]
    assert [d["status"] for d in world["decisions"]] == ["held"]


def test_verifier_is_on_in_the_shipped_config(config: AgentConfig) -> None:
    assert config.crew.verifier is True
