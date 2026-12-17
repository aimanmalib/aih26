"""Run trace: one entry per step (role, kind, tool, input, output, time, cost, error)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field


class Step(BaseModel):
    index: int
    role: str  # planner | executor | verifier | system
    kind: str  # model | tool | check | failover | retry | fallback | limit | final
    name: str = ""
    input: Any = None
    output: Any = None
    ms: float = 0.0
    cost_usd: float = 0.0
    error: str = ""
    at: float = Field(default_factory=time.time)


Listener = Callable[[Step], None]


class Trace:
    def __init__(self, run_id: str, listener: Listener | None = None) -> None:
        self.run_id = run_id
        self.steps: list[Step] = []
        self.listener = listener

    def add(self, role: str, kind: str, **fields: Any) -> Step:
        step = Step(index=len(self.steps), role=role, kind=kind, **fields)
        self.steps.append(step)
        if self.listener:
            self.listener(step)
        return step

    @property
    def cost_usd(self) -> float:
        return round(sum(s.cost_usd for s in self.steps), 6)

    def kinds(self) -> list[str]:
        return [s.kind for s in self.steps]

    def to_jsonl(self) -> str:
        return "\n".join(json.dumps(s.model_dump(), default=str) for s in self.steps)
