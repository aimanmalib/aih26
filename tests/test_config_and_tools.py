from __future__ import annotations

from typing import Any

from engine.config import load_config
from engine.executor import Executor
from engine.messages import ToolCall
from engine.trace import Trace
from tests.conftest import make_registry


def test_config_has_two_providers_in_failover_order() -> None:
    cfg = load_config()
    assert len(cfg.providers) >= 2
    assert {p.kind for p in cfg.providers} == {"anthropic", "openai_compatible"}
    assert len({p.name for p in cfg.providers}) == len(cfg.providers)
    assert all(p.model for p in cfg.providers)
    assert cfg.limits.max_cost_usd > 0


def test_cost_is_tokens_times_price() -> None:
    p = load_config().providers[0]
    assert p.cost_usd(1_000_000, 0) == p.price_in_per_mtok
    assert p.cost_usd(0, 1_000_000) == p.price_out_per_mtok


def test_tool_schema_comes_from_pydantic(world: dict[str, Any]) -> None:
    spec = {s.name: s for s in make_registry(world).specs()}["transfer"]
    schema = spec.input_schema
    assert schema["type"] == "object"
    assert set(schema["required"]) == {"source", "target", "amount"}
    assert schema["properties"]["amount"]["exclusiveMinimum"] == 0


def test_enabled_tools_filter(world: dict[str, Any]) -> None:
    names = [s.name for s in make_registry(world).specs({"get_balance"})]
    assert names == ["get_balance"]


def test_invalid_arguments_return_error_not_exception(world: dict[str, Any], config, checker) -> None:
    trace = Trace("t")
    ex = Executor(make_registry(world), checker, config.tools, trace, sleep=lambda s: None)
    res = ex.run(ToolCall(id="1", name="transfer", arguments={"source": "asha", "amount": -5}))
    assert res.is_error and "invalid arguments" in res.content and "target" in res.content
    assert world["balances"]["asha"] == 500.0


def test_unknown_tool_lists_available_tools(world: dict[str, Any], config, checker) -> None:
    ex = Executor(make_registry(world), checker, config.tools, Trace("t"), sleep=lambda s: None)
    res = ex.run(ToolCall(id="1", name="delete_everything", arguments={}))
    assert res.is_error and "get_balance" in res.content
