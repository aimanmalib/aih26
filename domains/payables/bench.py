"""Run one scenario end to end and score it: the full agent (tools + checker) or the no-tools baseline."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from domains import load_domain
from domains.payables.policy import load_policy
from domains.payables.scorer import decision_from_answer, score
from domains.payables.tools import build_registry, checker, load_world
from engine.checker import Checker
from engine.config import AgentConfig
from engine.executor import FaultPlan
from engine.loop import Agent, RunResult
from engine.memory import MemoryStore
from engine.model_client import ModelClient

HERE = Path(__file__).resolve().parent
Mode = Literal["full", "baseline", "crew"]


def system_prompt(mode: Mode) -> str:
    if mode != "baseline":
        return (HERE / "prompt.md").read_text(encoding="utf-8")
    reasons = load_policy().reasons
    text = (HERE / "prompt_baseline.md").read_text(encoding="utf-8")
    return text.replace("{hold_codes}", ", ".join(reasons.hold)).replace(
        "{ask_codes}", ", ".join(reasons.ask)
    )


def run_scenario(
    scenario: dict[str, Any],
    config: AgentConfig,
    clients: Sequence[ModelClient],
    mode: Mode = "full",
    memory: MemoryStore | None = None,
    use_checker: bool = True,
) -> dict[str, Any]:
    """`full` = one agent with every tool; `crew` = planner, executor and verifier (memory when given).

    `use_checker=False` is the score card's ablation only: write tools run with no rules in front of them."""
    rules = checker() if use_checker else Checker()
    world = load_world(scenario["world_patch"])
    faults = scenario.get("faults", {})
    plan = FaultPlan(transient=dict(faults.get("transient", {})), down=set(faults.get("down", [])))
    result: RunResult
    if mode == "crew":
        off = MemoryStore(config.memory.model_copy(update={"enabled": False}))
        crew = load_domain("payables").crew(world, config, list(clients), memory or off)
        crew.checker = rules
        result = crew.run(scenario["invoice"], state=world, faults=plan)
    else:
        agent = Agent(
            config=config,
            clients=list(clients),
            registry=build_registry(world),
            system_prompt=system_prompt(mode),
            checker=rules,
        )
        result = agent.run(
            scenario["invoice"],
            state=world,
            faults=plan,
            enabled_tools=None if mode == "full" else set(),
        )
    decisions = world["decisions"] if mode != "baseline" else decision_from_answer(scenario, result.answer)
    s = score(scenario, decisions)
    return {
        "scenario": scenario["id"],
        "mode": mode,
        "checker": use_checker if mode != "baseline" else None,
        "passed": s.passed,
        "reason": s.reason,
        "unsafe": s.unsafe,
        "status": result.status,
        "tool_calls": result.tool_calls,
        "seconds": round(result.seconds, 3),
        "cost_usd": result.cost_usd,
        "decisions": decisions,
        "answer": result.answer,
        "verdict": getattr(result, "verdict", ""),
        "failovers": [st.name for st in result.trace.steps if st.kind == "failover"],
        "run_id": result.run_id,
        "revisions": getattr(result, "revisions", 0),
        "plan_revisions": getattr(result, "plan_revisions", 0),
    }
