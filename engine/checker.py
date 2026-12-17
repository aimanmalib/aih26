"""The action checker runs BEFORE every tool that writes. It can allow, block, or hold for human approval."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel

Decision = Literal["allow", "block", "approve"]


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reason: str = ""
    rule: str = ""


# A rule looks at the tool name, its parsed arguments and the run's shared state, and returns a verdict
# when it applies (None = no opinion). Domains register their own rules; the engine stays generic.
Rule = Callable[[str, BaseModel, dict[str, Any]], Verdict | None]
Approver = Callable[[str, BaseModel, Verdict], bool]


@dataclass
class Checker:
    rules: list[tuple[str, Rule]] = field(default_factory=list)
    approver: Approver | None = None  # None = nobody is available, so held actions are not run

    def add(self, name: str, rule: Rule) -> None:
        self.rules.append((name, rule))

    def check(self, tool: str, args: BaseModel, state: dict[str, Any]) -> Verdict:
        held: Verdict | None = None
        for name, rule in self.rules:
            v = rule(tool, args, state)
            if v is None:
                continue
            v = Verdict(v.decision, v.reason, v.rule or name)
            if v.decision == "block":
                return v
            if v.decision == "approve" and held is None:
                held = v
        if held is not None:
            ok = self.approver(tool, args, held) if self.approver else False
            if ok:
                return Verdict("allow", f"approved: {held.reason}", held.rule)
            return Verdict("block", f"needs approval, not given: {held.reason}", held.rule)
        return Verdict("allow")
