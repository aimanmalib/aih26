"""The working plan: written by the planner, kept current by the executor through the update_plan tool."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from engine.tools import Tool
from engine.trace import Trace

StepStatus = Literal["todo", "done", "dropped"]
_ITEM = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+(.+?)\s*$")


class PlanStep(BaseModel):
    text: str = Field(min_length=2, description="What this step checks or does.")
    status: StepStatus = Field(default="todo", description="todo, done or dropped.")


class PlanUpdate(BaseModel):
    steps: list[PlanStep] = Field(min_length=1, description="The whole plan as it stands now, in order.")
    why: str = Field(default="", description="What you learned that changed the plan, in one sentence.")


def parse_plan(text: str) -> list[PlanStep]:
    """Numbered or bulleted lines become steps; a reply with no list becomes one step."""
    steps = [PlanStep(text=m.group(1)) for line in text.splitlines() if (m := _ITEM.match(line))]
    if not steps and text.strip():
        steps = [PlanStep(text=text.strip()[:200])]
    return steps


class Plan:
    """The current plan and how many times it was revised. Every change is written to the trace."""

    def __init__(self, trace: Trace, role: str = "executor") -> None:
        self.trace = trace
        self.role = role
        self.steps: list[PlanStep] = []
        self.revision = 0

    def set(self, steps: list[PlanStep], *, why: str = "", role: str | None = None) -> dict[str, Any]:
        self.steps = list(steps)
        self.revision += 1
        out = {"revision": self.revision, "steps": [s.model_dump() for s in self.steps], "why": why}
        self.trace.add(role or self.role, "plan", name=f"revision {self.revision}", output=out)
        return out

    def render(self) -> str:
        marks = {"todo": "[ ]", "done": "[x]", "dropped": "[-]"}
        return "\n".join(f"{i}. {marks[s.status]} {s.text}" for i, s in enumerate(self.steps, 1))

    def tool(self) -> Tool:
        def update(a: PlanUpdate) -> dict[str, Any]:
            return self.set(a.steps, why=a.why)

        return Tool(
            "update_plan",
            "Replace the working plan: mark steps done or dropped, add steps a result made necessary. "
            "Send the whole plan each time.",
            PlanUpdate,
            update,
        )

    def reminder(self, failed: bool) -> str:
        head = "A tool failed. " if failed else ""
        return (
            f"{head}Current plan (revision {self.revision}):\n{self.render()}\n"
            "If this result changes what is left to check, call update_plan before going on."
        )
