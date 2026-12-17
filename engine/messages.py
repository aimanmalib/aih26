"""Provider-neutral conversation types. Each model client converts these to its own wire format."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any]


class ToolResult(BaseModel):
    call_id: str
    content: str
    is_error: bool = False


class Message(BaseModel):
    role: Literal["user", "assistant"]
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_results: list[ToolResult] = Field(default_factory=list)
    # Exact content blocks returned by a provider, replayed unchanged to that same provider
    # (keeps thinking blocks valid). Other providers ignore it.
    raw: list[dict[str, Any]] | None = None
    raw_provider: str = ""


class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


class Usage(BaseModel):
    tokens_in: int = 0
    tokens_out: int = 0


class ModelReply(BaseModel):
    message: Message
    stop: Literal["end", "tool_use", "max_tokens", "refusal", "other"]
    usage: Usage
    provider: str
    model: str
    cost_usd: float = 0.0
