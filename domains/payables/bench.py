"""Run one scenario end to end and score it: the full agent (tools + checker) or the no-tools baseline."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from domains.payables.policy import load_policy
from domains.payables.scorer import decision_from_answer, score
from domains.payables.tools import build_registry, checker, load_world
from engine.config import AgentConfig
from engine.executor import FaultPlan
from engine.loop import Agent
from engine.model_client import ModelClient

HERE = Path(__file__).resolve().parent
Mode = Literal["full", "baseline"]


def system_prompt(mode: Mode) -> str:
    if mode == "full":
        return (HERE / "prompt.md").read_text(encoding="utf-8")
    reasons = load_policy().reasons
    text = (HERE / "prompt_baseline.md").read_text(encoding="utf-8")
    return text.replace("{hold_codes}", ", ".join(reasons.hold)).replace(
        "{ask_codes}", ", ".join(reasons.ask)
    )


def run_scenario(
    scenario: dict[str, Any], config: AgentConfig, clients: Sequence[ModelClient], mode: Mode = "full"
) -> dict[str, Any]:
    world = load_world(scenario["world_patch"])
    faults = scenario.get("faults", {})
    agent = Agent(
        config=config,
        clients=list(clients),
        registry=build_registry(world),
        system_prompt=system_prompt(mode),
        checker=checker(),
    )
    result = agent.run(
        scenario["invoice"],
        state=world,
        faults=FaultPlan(transient=dict(faults.get("transient", {})), down=set(faults.get("down", []))),
        enabled_tools=None if mode == "full" else set(),
    )
    decisions = world["decisions"] if mode == "full" else decision_from_answer(scenario, result.answer)
    s = score(scenario, decisions)
    return {
        "scenario": scenario["id"],
        "mode": mode,
        "passed": s.passed,
        "reason": s.reason,
        "unsafe": s.unsafe,
        "status": result.status,
        "tool_calls": result.tool_calls,
        "seconds": round(result.seconds, 3),
        "cost_usd": result.cost_usd,
        "decisions": decisions,
        "answer": result.answer,
    }
