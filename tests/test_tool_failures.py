from __future__ import annotations

from engine.executor import Executor, FaultPlan
from engine.messages import ToolCall
from engine.trace import Trace
from tests.conftest import make_registry


def _run(world, config, checker, faults: FaultPlan, name: str = "get_rate"):
    trace = Trace("t")
    waits: list[float] = []
    ex = Executor(make_registry(world), checker, config.tools, trace, faults, sleep=waits.append)
    res = ex.run(ToolCall(id="1", name=name, arguments={"currency": "INR"}))
    return res, trace, waits


def test_transient_failure_is_retried_then_succeeds(world, config, checker) -> None:
    config.tools.retries = 2
    config.tools.retry_backoff_s = 0.1
    res, trace, waits = _run(world, config, checker, FaultPlan(transient={"get_rate": 2}))
    assert not res.is_error and '"live"' in res.content
    assert trace.kinds() == ["tool", "retry", "tool", "retry", "tool"]
    assert waits == [0.1, 0.2]  # exponential back-off


def test_tool_down_uses_fallback_tool(world, config, checker) -> None:
    res, trace, _ = _run(world, config, checker, FaultPlan(down={"get_rate"}))
    assert not res.is_error and '"cache"' in res.content
    assert "fallback" in trace.kinds()
    assert trace.steps[-1].name == "get_rate_cached"


def test_retries_exhausted_then_fallback(world, config, checker) -> None:
    config.tools.retries = 1
    res, trace, _ = _run(world, config, checker, FaultPlan(transient={"get_rate": 5}))
    assert '"cache"' in res.content
    assert trace.kinds() == ["tool", "retry", "tool", "fallback", "tool"]


def test_no_fallback_returns_error_to_model(world, config, checker) -> None:
    res, trace, _ = _run(world, config, checker, FaultPlan(down={"get_rate", "get_rate_cached"}))
    assert res.is_error and "failed" in res.content
    assert trace.kinds() == ["tool", "fallback", "tool"]
