from __future__ import annotations

import json
from typing import Any

import anthropic
import httpx
import httpx2
import pytest

from engine.anthropic_client import AnthropicClient
from engine.fake_client import FakeClient, say
from engine.loop import Agent
from engine.messages import Message, ToolCall, ToolResult, ToolSpec
from engine.model_client import FailoverClient, ProviderError
from engine.openai_client import OpenAICompatibleClient
from tests.conftest import make_registry

SPEC = [ToolSpec(name="get_balance", description="x", input_schema={"type": "object", "properties": {}})]


def test_retryable_error_fails_over_and_is_traced(config, world, checker) -> None:
    primary = FakeClient([ProviderError("primary", "HTTP 529", retryable=True, status=529)], name="primary")
    backup = FakeClient([say("answer from backup", provider="backup")], name="backup")
    agent = Agent(config, [primary, backup], make_registry(world), "sys", checker)
    res = agent.run("hi")
    assert res.status == "done" and res.answer == "answer from backup"
    fo = [s for s in res.trace.steps if s.kind == "failover"]
    assert len(fo) == 1 and fo[0].name == "primary->backup" and "529" in fo[0].error


def test_run_stays_on_backup_after_failover() -> None:
    primary = FakeClient([ProviderError("p", "timeout", retryable=True), say("p")], name="p")
    backup = FakeClient([say("b1"), say("b2")], name="b")
    fc = FailoverClient([primary, backup])
    assert fc.complete("s", [], []).message.text == "b1"
    assert fc.complete("s", [], []).message.text == "b2"
    assert primary.calls == 1


def test_non_retryable_error_does_not_fail_over(config, world, checker) -> None:
    primary = FakeClient([ProviderError("p", "HTTP 400", retryable=False, status=400)], name="p")
    backup = FakeClient([say("b")], name="b")
    res = Agent(config, [primary, backup], make_registry(world), "sys", checker).run("hi")
    assert res.status == "model_error" and backup.calls == 0


def test_refusal_fails_over() -> None:
    refused = say("no")
    refused.stop = "refusal"
    fc = FailoverClient([FakeClient([refused], name="p"), FakeClient([say("ok")], name="b")])
    assert fc.complete("s", [], []).message.text == "ok"


def test_all_providers_down_is_model_error(config, world, checker) -> None:
    a = FakeClient([ProviderError("a", "HTTP 503", retryable=True)], name="a")
    b = FakeClient([ProviderError("b", "HTTP 429", retryable=True)], name="b")
    res = Agent(config, [a, b], make_registry(world), "sys", checker).run("hi")
    assert res.status == "model_error" and "all providers failed" in res.answer + res.trace.steps[-3].error


# --- real client code against mocked HTTP (no network) ---------------------------------------------------


def _anthropic(config, handler) -> AnthropicClient:
    settings = config.providers[0].model_copy(update={"refusal_fallback": ""})
    sdk = anthropic.Anthropic(
        api_key="test", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(handler))
    )
    return AnthropicClient(settings, client=sdk)


def test_anthropic_client_parses_tool_use_and_cost(config) -> None:
    sent: dict[str, Any] = {}

    def handler(req: httpx2.Request) -> httpx2.Response:
        sent.update(json.loads(req.content))
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": sent["model"],
                "content": [
                    {"type": "text", "text": "checking"},
                    {"type": "tool_use", "id": "tu_1", "name": "get_balance", "input": {"account": "asha"}},
                ],
                "stop_reason": "tool_use",
                "stop_sequence": None,
                "usage": {"input_tokens": 1000, "output_tokens": 100},
            },
        )

    client = _anthropic(config, handler)
    history = [
        Message(role="user", text="hi"),
        Message(role="assistant", tool_calls=[ToolCall(id="tu_0", name="get_balance", arguments={})]),
        Message(role="user", tool_results=[ToolResult(call_id="tu_0", content="boom", is_error=True)]),
    ]
    reply = client.complete("sys", history, SPEC)
    assert reply.stop == "tool_use" and reply.message.tool_calls[0].arguments == {"account": "asha"}
    assert reply.message.raw and reply.message.raw_provider == client.name
    p = config.providers[0]
    assert reply.cost_usd == pytest.approx(p.cost_usd(1000, 100))
    assert sent["model"] == p.model and sent["tools"][0]["name"] == "get_balance"
    assert sent["messages"][2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "tu_0",
        "content": "boom",
        "is_error": True,
    }


def test_anthropic_request_without_tools_has_no_tools_field(config) -> None:
    """The no-tools baseline sends no tool list at all, not an empty one."""
    sent: dict[str, Any] = {}

    def handler(req: httpx2.Request) -> httpx2.Response:
        sent.update(json.loads(req.content))
        return httpx2.Response(
            200,
            json={
                "id": "msg_2",
                "type": "message",
                "role": "assistant",
                "model": sent["model"],
                "content": [{"type": "text", "text": "Decision: PAY"}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 5},
            },
        )

    reply = _anthropic(config, handler).complete("sys", [Message(role="user", text="hi")], [])
    assert reply.message.text == "Decision: PAY" and "tools" not in sent


@pytest.mark.parametrize(
    "status,retryable", [(529, True), (500, True), (429, True), (400, False), (401, False)]
)
def test_anthropic_status_maps_to_retryable(config, status: int, retryable: bool) -> None:
    client = _anthropic(
        config,
        lambda r: httpx2.Response(status, json={"type": "error", "error": {"type": "x", "message": "x"}}),
    )
    with pytest.raises(ProviderError) as ei:
        client.complete("s", [Message(role="user", text="hi")], [])
    assert ei.value.retryable is retryable and ei.value.status == status


def _openai(config, handler) -> OpenAICompatibleClient:
    return OpenAICompatibleClient(
        config.providers[1], http=httpx.Client(transport=httpx.MockTransport(handler))
    )


def test_openai_compatible_client_round_trip(config) -> None:
    sent: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        sent.update(json.loads(req.content))
        return httpx.Response(
            200,
            json={
                "model": "m",
                "usage": {"prompt_tokens": 50, "completion_tokens": 7},
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "type": "function",
                                    "function": {"name": "get_balance", "arguments": '{"account": "ravi"}'},
                                }
                            ],
                        },
                    }
                ],
            },
        )

    history = [
        Message(role="user", text="hi"),
        Message(role="assistant", tool_calls=[ToolCall(id="c0", name="get_balance", arguments={})]),
        Message(role="user", tool_results=[ToolResult(call_id="c0", content="{}")]),
    ]
    reply = _openai(config, handler).complete("sys", history, SPEC)
    assert reply.stop == "tool_use" and reply.message.tool_calls[0].arguments == {"account": "ravi"}
    assert sent["stream"] is False and sent["messages"][0] == {"role": "system", "content": "sys"}
    assert sent["messages"][3] == {"role": "tool", "tool_call_id": "c0", "content": "{}"}
    # some servers (Workers AI) reject a null assistant content next to tool calls
    assert sent["messages"][2]["content"] == ""


@pytest.mark.parametrize("status,retryable", [(503, True), (429, True), (403, True), (400, False)])
def test_openai_compatible_status_maps_to_retryable(config, status: int, retryable: bool) -> None:
    with pytest.raises(ProviderError) as ei:
        _openai(config, lambda r: httpx.Response(status, json={})).complete("s", [], [])
    assert ei.value.retryable is retryable


def test_openai_compatible_timeout_is_retryable(config) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(ProviderError) as ei:
        _openai(config, handler).complete("s", [], [])
    assert ei.value.retryable
