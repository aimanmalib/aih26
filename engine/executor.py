"""Runs one tool call: validate, check (writes only), inject faults, retry, fall back; all traced."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from engine.checker import Checker
from engine.config import ToolSettings
from engine.messages import ToolCall, ToolResult
from engine.tools import Tool, ToolFailure, ToolRegistry, validation_message
from engine.trace import Trace


@dataclass
class FaultPlan:
    """Deliberate tool failures for tests and the live demo. `transient[name] = n` fails the next n calls
    with a retryable error; names in `down` fail every call (a tool that is switched off)."""

    transient: dict[str, int] = field(default_factory=dict)
    down: set[str] = field(default_factory=set)

    def maybe_fail(self, name: str) -> None:
        if name in self.down:
            raise ToolFailure(f"{name} is unavailable", transient=False)
        left = self.transient.get(name, 0)
        if left > 0:
            self.transient[name] = left - 1
            raise ToolFailure(f"{name} timed out (injected)", transient=True)


def _render(value: Any, limit: int) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f"... [truncated {len(text) - limit} chars]"


@dataclass
class Executor:
    registry: ToolRegistry
    checker: Checker
    settings: ToolSettings
    trace: Trace
    faults: FaultPlan = field(default_factory=FaultPlan)
    state: dict[str, Any] = field(default_factory=dict)
    role: str = "executor"
    sleep: Callable[[float], None] = time.sleep

    def run(self, call: ToolCall) -> ToolResult:
        tool = self.registry.get(call.name)
        if tool is None:
            self.trace.add(self.role, "tool", name=call.name, input=call.arguments, error="unknown tool")
            return self._error(
                call, f"unknown tool {call.name!r}; available: {', '.join(self.registry.names())}"
            )
        try:
            args = tool.parse(call.arguments)
        except ValidationError as err:
            self.trace.add(
                self.role, "tool", name=call.name, input=call.arguments, error=validation_message(err)
            )
            return self._error(call, validation_message(err))
        if tool.writes:
            verdict = self.checker.check(tool.name, args, self.state)
            self.trace.add(
                self.role,
                "check",
                name=tool.name,
                input=call.arguments,
                output={"decision": verdict.decision, "rule": verdict.rule, "reason": verdict.reason},
            )
            if verdict.decision != "allow":
                return ToolResult(
                    call_id=call.id,
                    is_error=True,
                    content=f"BLOCKED by checker rule {verdict.rule!r}: {verdict.reason}",
                )
        return self._attempt(call, tool, args, chain=[tool.name])

    def _attempt(self, call: ToolCall, tool: Tool, args: BaseModel, chain: list[str]) -> ToolResult:
        delay = self.settings.retry_backoff_s
        err: ToolFailure | None = None
        for attempt in range(self.settings.retries + 1):
            t0 = time.perf_counter()
            try:
                self.faults.maybe_fail(tool.name)
                out = tool.handler(args)
            except ToolFailure as e:
                err = e
                ms = (time.perf_counter() - t0) * 1000
                self.trace.add(
                    self.role, "tool", name=tool.name, input=args.model_dump(), ms=ms, error=str(e)
                )
                if not e.transient or attempt == self.settings.retries:
                    break
                self.trace.add(
                    self.role, "retry", name=tool.name, output={"attempt": attempt + 2, "wait_s": delay}
                )
                self.sleep(delay)
                delay *= 2
                continue
            ms = (time.perf_counter() - t0) * 1000
            text = _render(out, self.settings.max_result_chars)
            self.trace.add(self.role, "tool", name=tool.name, input=args.model_dump(), output=out, ms=ms)
            return ToolResult(call_id=call.id, content=text)
        fb = self.registry.get(tool.fallback) if tool.fallback else None
        if fb is not None and fb.name not in chain:
            try:
                fb_args = fb.parse(args.model_dump())
            except ValidationError as e:
                return self._error(
                    call,
                    f"{tool.name} failed ({err}); fallback {fb.name} rejected input: "
                    + validation_message(e),
                )
            self.trace.add(self.role, "fallback", name=fb.name, input={"from": tool.name, "reason": str(err)})
            return self._attempt(call, fb, fb_args, chain + [fb.name])
        return self._error(
            call, f"{tool.name} failed: {err}. Try another approach or report what is missing."
        )

    def _error(self, call: ToolCall, message: str) -> ToolResult:
        return ToolResult(call_id=call.id, content=message, is_error=True)
