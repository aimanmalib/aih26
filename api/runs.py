"""Run store: starts agent runs on worker threads and keeps their live trace for the API and the stream."""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Literal

from domains import Domain
from engine.config import AgentConfig
from engine.crew import CrewResult
from engine.executor import FaultPlan
from engine.loop import Agent, RunResult
from engine.memory import MemoryStore
from engine.model_client import ModelClient
from engine.trace import Step

ClientsFactory = Callable[[], list[ModelClient]]
FINAL = "final"
Mode = Literal["crew", "single"]


def step_json(step: Step) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(json.dumps(step.model_dump(), default=str))
    return out


@dataclass
class RunRecord:
    run_id: str
    task: str
    created: float = field(default_factory=time.time)
    status: str = (
        "queued"  # queued | running | then the loop's final status (done, max_steps, model_error, ...)
    )
    answer: str = ""
    seconds: float = 0.0
    cost_usd: float = 0.0
    tool_calls: int = 0
    mode: str = "single"
    verdict: str = ""  # crew only: confirmed | escalated | skipped
    revisions: int = 0  # crew only: decisions the verifier sent back
    plan_revisions: int = 0
    tool_off: str | None = None  # a tool the visitor switched off for this run
    steps: list[dict[str, Any]] = field(default_factory=list)
    finished: threading.Event = field(default_factory=threading.Event)

    def summary(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "answer": self.answer,
            "seconds": round(self.seconds, 3),
            "cost_usd": self.cost_usd,
            "tool_calls": self.tool_calls,
            "mode": self.mode,
            "verdict": self.verdict,
            "revisions": self.revisions,
            "plan_revisions": self.plan_revisions,
            "tool_off": self.tool_off,
            "steps": len(self.steps),
            "finished": self.finished.is_set(),
        }


class Busy(Exception):
    """Too many runs waiting; the caller should try again shortly."""


class RunStore:
    def __init__(
        self,
        agent_config: AgentConfig,
        domain: Domain,
        clients_factory: ClientsFactory,
        *,
        max_concurrent: int,
        max_queued: int,
        keep_last: int,
        mode: Mode = "single",
        memory: MemoryStore | None = None,
        keep_detail: bool = True,
        on_cost: Callable[[float], None] | None = None,
    ) -> None:
        self.agent_config = agent_config
        self.domain = domain
        self.clients_factory = clients_factory
        self.max_open = max_concurrent + max_queued
        self.keep_last = keep_last
        self.mode = mode
        off = agent_config.memory.model_copy(update={"enabled": False})
        self.memory = memory or MemoryStore(off)
        self.keep_detail = keep_detail
        self.on_cost = on_cost
        self._pool = ThreadPoolExecutor(max_workers=max_concurrent, thread_name_prefix="run")
        self._runs: OrderedDict[str, RunRecord] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, run_id: str) -> RunRecord | None:
        with self._lock:
            return self._runs.get(run_id)

    def open_runs(self) -> int:
        with self._lock:
            return sum(1 for r in self._runs.values() if not r.finished.is_set())

    def start(self, task: str, tool_off: str | None = None) -> RunRecord:
        with self._lock:
            if sum(1 for r in self._runs.values() if not r.finished.is_set()) >= self.max_open:
                raise Busy()
            rec = RunRecord(run_id=uuid.uuid4().hex[:12], task=task, mode=self.mode, tool_off=tool_off)
            self._runs[rec.run_id] = rec
            self._trim()
        self._pool.submit(self._execute, rec)
        return rec

    def _trim(self) -> None:
        done = [k for k, r in self._runs.items() if r.finished.is_set()]
        for k in done[: max(0, len(self._runs) - self.keep_last)]:
            del self._runs[k]

    def _run(self, rec: RunRecord) -> RunResult:
        world = self.domain.new_world()
        listener = lambda s: rec.steps.append(step_json(s))  # noqa: E731
        faults = FaultPlan(down={rec.tool_off} if rec.tool_off else set())
        if self.mode == "crew":
            crew = self.domain.crew(
                world, self.agent_config, self.clients_factory(), self.memory, keep_detail=self.keep_detail
            )
            return crew.run(rec.task, state=world, faults=faults, listener=listener, run_id=rec.run_id)
        agent = Agent(
            config=self.agent_config,
            clients=self.clients_factory(),
            registry=self.domain.registry(world),
            system_prompt=self.domain.system_prompt,
            checker=self.domain.checker(),
        )
        return agent.run(rec.task, state=world, faults=faults, listener=listener, run_id=rec.run_id)

    def _execute(self, rec: RunRecord) -> None:
        rec.status = "running"
        try:
            result = self._run(rec)
            rec.answer = result.answer
            rec.seconds = result.seconds
            rec.cost_usd = result.cost_usd
            rec.tool_calls = result.tool_calls
            rec.status = result.status
            if isinstance(result, CrewResult):
                rec.verdict = result.verdict
                rec.revisions = result.revisions
                rec.plan_revisions = result.plan_revisions
        except Exception as err:  # a bug must still end the run visibly, never hang the stream
            rec.steps.append(
                {
                    "index": len(rec.steps),
                    "role": "system",
                    "kind": FINAL,
                    "name": "error",
                    "error": repr(err),
                }
            )
            rec.status = "error"
        finally:
            if self.on_cost:
                self.on_cost(sum(float(st.get("cost_usd") or 0) for st in rec.steps))
            rec.finished.set()

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
