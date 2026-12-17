"""A scripted model client for tests and offline replay. No network, same answer every time."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from engine.messages import Message, ModelReply, ToolCall, ToolSpec, Usage
from engine.model_client import ProviderError

Script = Callable[[Sequence[Message]], ModelReply | ProviderError]


def say(text: str, provider: str = "fake", cost: float = 0.0) -> ModelReply:
    return ModelReply(
        message=Message(role="assistant", text=text),
        stop="end",
        usage=Usage(tokens_in=10, tokens_out=5),
        provider=provider,
        model="fake",
        cost_usd=cost,
    )


def call(
    name: str, provider: str = "fake", cost: float = 0.0, text: str = "", **arguments: object
) -> ModelReply:
    tc = ToolCall(
        id=f"c{abs(hash((name, str(sorted(arguments.items()))))) % 10**8}",
        name=name,
        arguments=dict(arguments),
    )
    return ModelReply(
        message=Message(role="assistant", text=text, tool_calls=[tc]),
        stop="tool_use",
        usage=Usage(tokens_in=10, tokens_out=5),
        provider=provider,
        model="fake",
        cost_usd=cost,
    )


class FakeClient:
    """Replies from a list (one per call) or from a function of the conversation so far."""

    def __init__(self, replies: Sequence[ModelReply | ProviderError] | Script, name: str = "fake") -> None:
        self.name = name
        self.model = "fake"
        self._replies = replies
        self.calls = 0
        self.seen: list[list[Message]] = []

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> ModelReply:
        self.seen.append(list(messages))
        idx = self.calls
        self.calls += 1
        if callable(self._replies):
            out = self._replies(messages)
        else:
            out = self._replies[min(idx, len(self._replies) - 1)]
        if isinstance(out, ProviderError):
            raise out
        return out
