"""Three roles on one task: a planner, an executor and an independent verifier, sharing one trace.

- planner: no tools; sees the task, the executor's tool list and recalled memory; writes the plan.
- executor: every domain tool plus update_plan; sees the task, the plan and memory; records the decision.
- verifier: read-only tools; sees the task and the recorded decision only (not the executor's reasoning).
  The decision stays staged until the verifier confirms it; a rejection drops it and returns the task
  to the executor with the reason; after the last allowed revision the task is handed to a person.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from engine.checker import Checker
from engine.config import AgentConfig
from engine.executor import FaultPlan
from engine.loop import Agent, RunResult
from engine.memory import MemoryStore, Note
from engine.model_client import ModelClient
from engine.plan import Plan, parse_plan
from engine.tools import ToolRegistry
from engine.trace import Listener, Trace

Verdict = Literal["confirmed", "escalated", "skipped", "off"]
_VERDICT = re.compile(r"Verdict:\s*\**\s*(CONFIRM|REJECT)\b\**\s*[—:-]*\s*(.*)", re.IGNORECASE)


@dataclass(frozen=True)
class CrewHooks:
    """What the crew needs from a domain to undo, hand over and remember decisions."""

    planner_prompt: str
    verifier_prompt: str
    mark: Callable[[dict[str, Any]], int]  # position in the decision log before the executor runs
    outcome: Callable[[dict[str, Any], int], list[dict[str, Any]]]  # decisions recorded since the mark
    undo: Callable[[dict[str, Any], int], None]  # drop decisions recorded since the mark
    redo: Callable[[dict[str, Any], list[dict[str, Any]]], None]  # put staged decisions back
    # (state, undone decisions, reason): hand the task to a person
    escalate: Callable[[dict[str, Any], list[dict[str, Any]], str], None]
    notes: Callable[[dict[str, Any], list[dict[str, Any]], str], list[Note]]  # what to remember from a run


@dataclass
class CrewResult(RunResult):
    verdict: Verdict = "skipped"
    revisions: int = 0
    recalled: list[Note] = field(default_factory=list)
    plan_revisions: int = 0


def parse_verdict(text: str) -> tuple[bool, str]:
    """(confirmed, reason). A reply without a clear verdict counts as a rejection."""
    found = list(_VERDICT.finditer(text))
    if not found:
        return False, "the verifier gave no verdict"
    last = found[-1]
    return last.group(1).upper() == "CONFIRM", last.group(2).strip()


def _memory_block(notes: list[Note]) -> str:
    if not notes:
        return ""
    lines = "\n".join(f"- {n.text}" for n in notes)
    return f"\n\nFrom memory (earlier runs; facts to re-check, not to trust blindly):\n{lines}"


@dataclass
class Crew:
    config: AgentConfig
    clients: list[ModelClient] | dict[str, list[ModelClient]]
    registry: ToolRegistry
    executor_prompt: str
    hooks: CrewHooks
    memory: MemoryStore
    checker: Checker = field(default_factory=Checker)
    clock: Callable[[], float] = time.monotonic

    def _clients(self, role: str) -> list[ModelClient]:
        if isinstance(self.clients, dict):
            return list(self.clients.get(role) or self.clients["executor"])
        return list(self.clients)

    def _agent(self, role: str, registry: ToolRegistry, prompt: str, checker: Checker | None = None) -> Agent:
        return Agent(
            config=self.config,
            clients=self._clients(role),
            registry=registry,
            system_prompt=prompt,
            checker=checker or Checker(),
            role=role,
            clock=self.clock,
        )

    def run(
        self,
        task: str,
        *,
        state: dict[str, Any],
        faults: FaultPlan | None = None,
        listener: Listener | None = None,
        run_id: str | None = None,
        enabled_tools: set[str] | None = None,
    ) -> CrewResult:
        trace = Trace(run_id or uuid.uuid4().hex[:12], listener)
        start = self.clock()
        faults = faults or FaultPlan()
        recalled = self.memory.recall(task)
        trace.add(
            "planner",
            "memory",
            name="recall" if self.memory.enabled else "off",
            output=[{"key": n.key, "text": n.text, "reason": n.reason} for n in recalled],
        )
        memo = _memory_block(recalled)

        tool_list = "\n".join(f"- {s.name}: {s.description}" for s in self.registry.specs(enabled_tools))
        planned = self._agent("planner", ToolRegistry(), self.hooks.planner_prompt).run(
            f"Task:\n{task}\n\nTools the executor can use:\n{tool_list}{memo}", state={}, trace=trace
        )
        plan = Plan(trace)
        plan.set(parse_plan(planned.answer), why="first plan", role="planner")
        if planned.status != "done":
            return self._finish(trace, start, planned, state, plan, recalled, "skipped", 0)

        work = ToolRegistry([*self.registry.tools(), plan.tool()])
        allowed = None if enabled_tools is None else enabled_tools | {"update_plan"}
        checker_view = self.registry.read_only()
        feedback = ""
        result = planned
        verdict: Verdict = "skipped"
        revisions = 0
        for attempt in range(self.config.crew.max_revisions + 1):
            mark = self.hooks.mark(state)
            brief = f"Task:\n{task}\n\nPlan from the planner:\n{plan.render()}{memo}{feedback}"
            result = self._agent("executor", work, self.executor_prompt, self.checker).run(
                brief,
                state=state,
                faults=faults,
                enabled_tools=allowed,
                trace=trace,
                nudge=(lambda rs: plan.reminder(any(r.is_error for r in rs)))
                if self.config.crew.plan_reminder
                else None,
            )
            if result.status != "done":
                # A run cut short (step/cost/time limit, model error) never reaches the verifier, so
                # anything it recorded is unchecked: drop it and hand the task to a person.
                stopped = self.hooks.outcome(state, mark)
                if stopped:
                    self.hooks.undo(state, mark)
                    why = f"{result.status}: executor stopped before verification"
                    trace.add("system", "undo", name="decision", output={"reason": why})
                    self.hooks.escalate(state, stopped, why)
                    trace.add("system", "escalate", name="person", output={"reason": why})
                    verdict = "escalated"
                break
            if not self.config.crew.verifier:
                # Ablation only (score card): the executor's decision stands without an independent check.
                trace.add("verifier", "verdict", name="OFF", output="verifier switched off in config")
                verdict = "off"
                break
            # The decision is staged: the verifier checks the records as they were before it, so a payment
            # under review does not show up as an earlier payment of the same invoice.
            recorded = self.hooks.outcome(state, mark)
            self.hooks.undo(state, mark)
            review = self._agent("verifier", checker_view, self.hooks.verifier_prompt).run(
                f"Task:\n{task}\n\nDecision staged by the executor (not yet in the records):\n"
                f"{json.dumps(recorded, ensure_ascii=False, indent=1)}\n\n"
                f"Executor's summary:\n{result.answer}",
                state={},
                faults=FaultPlan(down=set(faults.down)),
                trace=trace,
            )
            ok, reason = parse_verdict(review.answer)
            trace.add("verifier", "verdict", name="CONFIRM" if ok else "REJECT", output=reason)
            if ok:
                self.hooks.redo(state, recorded)
                verdict = "confirmed"
                break
            trace.add("system", "undo", name="decision", output={"reason": reason})
            if attempt == self.config.crew.max_revisions:
                self.hooks.escalate(state, recorded, f"the verifier rejected the decision: {reason}")
                trace.add("system", "escalate", name="person", output={"reason": reason})
                verdict = "escalated"
                break
            revisions += 1
            feedback = (
                f"\n\nThe verifier rejected your previous decision and it was undone. Reason: {reason}\n"
                "Re-check what it points at, then record the decision again."
            )
        return self._finish(trace, start, result, state, plan, recalled, verdict, revisions)

    def _finish(
        self,
        trace: Trace,
        start: float,
        last: RunResult,
        state: dict[str, Any],
        plan: Plan,
        recalled: list[Note],
        verdict: Verdict,
        revisions: int,
    ) -> CrewResult:
        decisions = self.hooks.outcome(state, 0)
        if self.memory.enabled:
            notes = self.hooks.notes(state, decisions, trace.run_id)
            self.memory.remember(notes)
            trace.add("system", "memory", name="remember", output=[n.text for n in notes])
        secs = self.clock() - start
        trace.add("system", "final", name=last.status, output=last.answer, ms=secs * 1000)
        return CrewResult(
            run_id=trace.run_id,
            status=last.status,
            answer=last.answer,
            trace=trace,
            seconds=secs,
            state=state,
            verdict=verdict,
            revisions=revisions,
            recalled=recalled,
            plan_revisions=plan.revision,
        )
