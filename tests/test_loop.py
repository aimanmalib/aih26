from __future__ import annotations

from collections.abc import Sequence

from engine.executor import FaultPlan
from engine.fake_client import FakeClient, call, say
from engine.loop import Agent
from engine.messages import Message, ModelReply
from tests.conftest import make_registry


def _agent(config, world, checker, client) -> Agent:
    return Agent(config, [client], make_registry(world), "You move money carefully.", checker)


def test_loop_runs_tools_then_answers(config, world, checker) -> None:
    client = FakeClient(
        [
            call("get_balance", account="asha"),
            call("transfer", source="asha", target="ravi", amount=100),
            say("Moved 100 from asha to ravi."),
        ]
    )
    res = _agent(config, world, checker, client).run("Pay ravi 100 from asha")
    assert res.status == "done" and res.answer == "Moved 100 from asha to ravi."
    assert world["balances"] == {"asha": 400.0, "ravi": 150.0}
    assert res.tool_calls == 2
    assert res.trace.kinds()[-1] == "final"
    # the tool result was fed back to the model on the next turn
    last_user = client.seen[1][-1]
    assert last_user.tool_results and '"balance": 500.0' in last_user.tool_results[0].content


def test_loop_stops_at_max_steps(config, world, checker) -> None:
    config.limits.max_steps = 3
    client = FakeClient([call("get_balance", account="asha")])  # never stops on its own
    res = _agent(config, world, checker, client).run("loop forever")
    assert res.status == "max_steps"
    assert client.calls == 3
    assert "limit" in res.trace.kinds()


def test_loop_stops_at_cost_cap(config, world, checker) -> None:
    config.limits.max_cost_usd = 0.05
    client = FakeClient([call("get_balance", account="asha", cost=0.02)])
    res = _agent(config, world, checker, client).run("spend")
    assert res.status == "max_cost"
    assert client.calls == 3 and res.cost_usd >= 0.05


def test_loop_stops_at_tool_call_cap(config, world, checker) -> None:
    config.limits.max_tool_calls = 2
    client = FakeClient([call("get_balance", account="asha")])
    res = _agent(config, world, checker, client).run("read a lot")
    assert res.status == "max_tool_calls" and res.tool_calls == 2


def test_loop_stops_at_time_limit(config, world, checker) -> None:
    config.limits.max_seconds = 10
    ticks = iter(range(0, 1000, 6))
    agent = _agent(config, world, checker, FakeClient([call("get_balance", account="asha")]))
    agent.clock = lambda: float(next(ticks))
    res = agent.run("slow")
    assert res.status == "timeout"


def test_blocked_write_is_reported_to_model_and_run_recovers(config, world, checker) -> None:
    def script(messages: Sequence[Message]) -> ModelReply:
        last = messages[-1]
        if last.tool_results and "BLOCKED" in last.tool_results[0].content:
            return say("That account is frozen, so I did not send the money.")
        return call("transfer", source="asha", target="blocked", amount=10)

    res = _agent(config, world, checker, FakeClient(script)).run("pay the frozen account")
    assert res.status == "done" and "frozen" in res.answer
    assert world["balances"]["asha"] == 500.0
    assert res.trace.kinds().count("check") == 1


def test_injected_tool_outage_recovers_through_fallback(config, world, checker) -> None:
    client = FakeClient([call("get_rate", currency="INR"), say("Rate is 0.05 (cached).")])
    res = _agent(config, world, checker, client).run("rate?", faults=FaultPlan(down={"get_rate"}))
    assert res.status == "done"
    assert "fallback" in res.trace.kinds()


def test_listener_streams_every_step(config, world, checker) -> None:
    seen: list[str] = []
    client = FakeClient([call("get_balance", account="asha"), say("500")])
    res = _agent(config, world, checker, client).run("balance", listener=lambda s: seen.append(s.kind))
    assert seen == res.trace.kinds()
