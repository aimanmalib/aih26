"""The agent loop: ask the model, run the tools it asks for, feed results back, stop on answer or limit."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from engine.checker import Checker
from engine.config import AgentConfig
from engine.executor import Executor, FaultPlan
from engine.messages import Message, ToolResult
from engine.model_client import FailoverClient, ModelClient, ProviderError
from engine.tools import ToolRegistry
from engine.trace import Listener, Trace

Status = Literal["done", "max_steps", "max_tool_calls", "max_cost", "timeout", "model_error", "incomplete"]


@dataclass
class RunResult:
    run_id: str
    status: Status
    answer: str
    trace: Trace
    seconds: float
    state: dict[str, object] = field(default_factory=dict)

    @property
    def cost_usd(self) -> float:
        return self.trace.cost_usd

    @property
    def tool_calls(self) -> int:
        return sum(1 for s in self.trace.steps if s.kind == "tool")


@dataclass
class Agent:
    config: AgentConfig
    clients: list[ModelClient]
    registry: ToolRegistry
    system_prompt: str
    checker: Checker = field(default_factory=Checker)
    role: str = "executor"
    clock: Callable[[], float] = time.monotonic

    def run(
        self,
        task: str,
        *,
        faults: FaultPlan | None = None,
        state: dict[str, object] | None = None,
        enabled_tools: set[str] | None = None,
        listener: Listener | None = None,
        run_id: str | None = None,
        trace: Trace | None = None,
        nudge: Callable[[list[ToolResult]], str] | None = None,
    ) -> RunResult:
        """`trace` lets several roles write one trace; `nudge` adds text after each batch of tool results."""
        lim = self.config.limits
        end_kind = "final" if trace is None else "end"  # a shared trace gets one final step, from its owner
        trace = trace or Trace(run_id or uuid.uuid4().hex[:12], listener)
        shared: dict[str, object] = state if state is not None else {}
        model = FailoverClient(
            self.clients,
            on_failover=lambda a, b, e: trace.add("system", "failover", name=f"{a}->{b}", error=str(e)),
        )
        executor = Executor(
            self.registry,
            self.checker,
            self.config.tools,
            trace,
            faults or FaultPlan(),
            shared,
            role=self.role,
        )
        specs = self.registry.specs(enabled_tools)
        messages: list[Message] = [Message(role="user", text=task)]
        start = self.clock()
        answer = ""

        def finish(status: Status, note: str = "") -> RunResult:
            secs = self.clock() - start
            if status != "done":
                trace.add("system", "limit", name=status, output=note)
            trace.add(
                self.role if end_kind == "end" else "system",
                end_kind,
                name=status,
                output=answer,
                ms=secs * 1000,
            )
            return RunResult(trace.run_id, status, answer, trace, secs, shared)

        for _ in range(lim.max_steps):
            if self.clock() - start > lim.max_seconds:
                return finish("timeout", f"over {lim.max_seconds}s")
            if trace.cost_usd >= lim.max_cost_usd:
                return finish("max_cost", f"spent {trace.cost_usd} of {lim.max_cost_usd} USD")
            t0 = self.clock()
            try:
                reply = model.complete(self.system_prompt, messages, specs)
            except ProviderError as err:
                trace.add(self.role, "model", name=model.name, error=str(err), ms=(self.clock() - t0) * 1000)
                return finish("model_error", str(err))
            trace.add(
                self.role,
                "model",
                name=f"{reply.provider}:{reply.model}",
                output={
                    "text": reply.message.text,
                    "tool_calls": [c.model_dump() for c in reply.message.tool_calls],
                    "stop": reply.stop,
                    "tokens_in": reply.usage.tokens_in,
                    "tokens_out": reply.usage.tokens_out,
                },
                ms=(self.clock() - t0) * 1000,
                cost_usd=reply.cost_usd,
            )
            messages.append(reply.message)
            if reply.message.text:
                answer = reply.message.text
            if not reply.message.tool_calls:
                if reply.stop in ("end", "other"):
                    return finish("done")
                return finish("incomplete", f"model stopped with {reply.stop}")
            results = []
            for call in reply.message.tool_calls:
                if sum(1 for s in trace.steps if s.kind == "tool") >= lim.max_tool_calls:
                    return finish("max_tool_calls", f"{lim.max_tool_calls} tool calls")
                results.append(executor.run(call))
            messages.append(Message(role="user", tool_results=results, text=nudge(results) if nudge else ""))
        return finish("max_steps", f"{lim.max_steps} model turns")
