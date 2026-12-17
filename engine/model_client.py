"""Model client interface, provider errors and automatic failover between providers."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from engine.messages import Message, ModelReply, ToolSpec


class ProviderError(Exception):
    """A model call failed. `retryable` errors (rate limit, 5xx, timeout, refusal) trigger failover."""

    def __init__(self, provider: str, message: str, *, retryable: bool, status: int | None = None) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.retryable = retryable
        self.status = status


def is_retryable_status(status: int | None) -> bool:
    return status is not None and (status == 429 or status == 408 or status >= 500)


class ModelClient(Protocol):
    name: str
    model: str

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> ModelReply: ...


FailoverHook = Callable[[str, str, ProviderError], object]


class FailoverClient:
    """Tries each provider in order. A retryable error moves to the next one; the switch is reported.

    Once a provider fails, the run stays on the next provider (no flapping back mid-run).
    """

    def __init__(self, clients: Sequence[ModelClient], on_failover: FailoverHook | None = None) -> None:
        if not clients:
            raise ValueError("at least one model client is required")
        self.clients = list(clients)
        self.on_failover = on_failover
        self.active = 0

    @property
    def name(self) -> str:
        return self.clients[self.active].name

    @property
    def model(self) -> str:
        return self.clients[self.active].model

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> ModelReply:
        last: ProviderError | None = None
        for idx in range(self.active, len(self.clients)):
            client = self.clients[idx]
            try:
                reply = client.complete(system, messages, tools)
            except ProviderError as err:
                if not err.retryable:
                    raise
                last = err
                if idx + 1 < len(self.clients) and self.on_failover:
                    self.on_failover(client.name, self.clients[idx + 1].name, err)
                continue
            if reply.stop == "refusal" and idx + 1 < len(self.clients):
                refused = ProviderError(client.name, "model refused the request", retryable=True)
                last = refused
                if self.on_failover:
                    self.on_failover(client.name, self.clients[idx + 1].name, refused)
                continue
            self.active = idx
            return reply
        assert last is not None
        raise ProviderError(last.provider, f"all providers failed; last error: {last}", retryable=False)
