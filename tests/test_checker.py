from __future__ import annotations

from typing import Any

from engine.executor import Executor
from engine.messages import ToolCall
from engine.trace import Trace
from tests.conftest import make_registry


def _ex(world, config, checker, trace: Trace) -> Executor:
    return Executor(make_registry(world), checker, config.tools, trace, sleep=lambda s: None)


def test_checker_blocks_forbidden_write_before_it_runs(world: dict[str, Any], config, checker) -> None:
    trace = Trace("t")
    res = _ex(world, config, checker, trace).run(
        ToolCall(id="1", name="transfer", arguments={"source": "asha", "target": "blocked", "amount": 10})
    )
    assert res.is_error and "BLOCKED" in res.content and "frozen" in res.content
    assert world["balances"]["asha"] == 500.0  # nothing moved
    assert trace.kinds() == ["check"]  # the tool itself never ran
    assert trace.steps[0].output["decision"] == "block"


def test_checker_holds_large_write_when_no_person_is_available(world, config, checker) -> None:
    res = _ex(world, config, checker, Trace("t")).run(
        ToolCall(id="1", name="transfer", arguments={"source": "asha", "target": "ravi", "amount": 5000})
    )
    assert res.is_error and "needs approval" in res.content
    assert world["balances"]["ravi"] == 50.0


def test_approved_write_runs(world, config, checker) -> None:
    seen = []
    checker.approver = lambda tool, args, verdict: seen.append(tool) or True
    trace = Trace("t")
    res = _ex(world, config, checker, trace).run(
        ToolCall(id="1", name="transfer", arguments={"source": "asha", "target": "ravi", "amount": 5000})
    )
    assert not res.is_error and seen == ["transfer"]
    assert world["balances"]["ravi"] == 5050.0
    assert trace.kinds() == ["check", "tool"]


def test_allowed_write_runs_and_reads_skip_checker(world, config, checker) -> None:
    trace = Trace("t")
    ex = _ex(world, config, checker, trace)
    ex.run(ToolCall(id="1", name="get_balance", arguments={"account": "asha"}))
    ex.run(ToolCall(id="2", name="transfer", arguments={"source": "asha", "target": "ravi", "amount": 20}))
    assert trace.kinds() == ["tool", "check", "tool"]
    assert world["balances"] == {"asha": 480.0, "ravi": 70.0}
