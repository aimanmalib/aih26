"""Claude through the official Anthropic SDK (Messages API, manual tool loop)."""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

import anthropic

from engine.config import ProviderSettings
from engine.messages import Message, ModelReply, ToolCall, ToolSpec, Usage
from engine.model_client import ProviderError, is_retryable_status

_STOP = {"end_turn": "end", "tool_use": "tool_use", "max_tokens": "max_tokens", "refusal": "refusal"}


def to_wire(messages: Sequence[Message], provider: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "assistant":
            if m.raw is not None and m.raw_provider == provider:
                content: list[dict[str, Any]] = list(m.raw)
            else:
                content = [{"type": "text", "text": m.text}] if m.text else []
                content += [
                    {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                    for c in m.tool_calls
                ]
            out.append({"role": "assistant", "content": content})
        else:
            blocks: list[dict[str, Any]] = [
                {
                    "type": "tool_result",
                    "tool_use_id": r.call_id,
                    "content": r.content,
                    "is_error": r.is_error,
                }
                for r in m.tool_results
            ]
            if m.text:
                blocks.append({"type": "text", "text": m.text})
            out.append({"role": "user", "content": blocks})
    return out


class AnthropicClient:
    def __init__(self, settings: ProviderSettings, client: anthropic.Anthropic | None = None) -> None:
        self.settings = settings
        self.name = settings.name
        self.model = settings.model
        self._client = client or anthropic.Anthropic(
            api_key=os.environ.get(settings.api_key_env) or None,
            timeout=settings.timeout_s,
            max_retries=settings.sdk_max_retries,
        )

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> ModelReply:
        s = self.settings
        params: dict[str, Any] = {
            "model": s.model,
            "max_tokens": s.max_tokens,
            "system": system,
            "messages": to_wire(messages, self.name),
        }
        if tools:  # the no-tools baseline sends none at all
            params["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools
            ]
        if s.effort:
            params["output_config"] = {"effort": s.effort}
        try:
            if s.refusal_fallback == "default":
                resp: Any = self._client.beta.messages.create(
                    **params, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
                )
            else:
                resp = self._client.messages.create(**params)
        except anthropic.APIStatusError as err:
            raise ProviderError(
                self.name,
                f"HTTP {err.status_code}",
                retryable=is_retryable_status(err.status_code),
                status=err.status_code,
            ) from err
        except anthropic.APITimeoutError as err:
            raise ProviderError(self.name, "timeout", retryable=True) from err
        except anthropic.APIConnectionError as err:
            raise ProviderError(self.name, "connection error", retryable=True) from err
        return self._reply(resp)

    def _reply(self, resp: Any) -> ModelReply:
        raw = [b.model_dump(exclude_none=True) for b in resp.content]
        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [
            ToolCall(id=b.id, name=b.name, arguments=dict(b.input))
            for b in resp.content
            if b.type == "tool_use"
        ]
        usage = Usage(tokens_in=resp.usage.input_tokens or 0, tokens_out=resp.usage.output_tokens or 0)
        return ModelReply(
            message=Message(role="assistant", text=text, tool_calls=calls, raw=raw, raw_provider=self.name),
            stop=_STOP.get(str(resp.stop_reason), "other"),  # type: ignore[arg-type]
            usage=usage,
            provider=self.name,
            model=str(getattr(resp, "model", self.model)),
            cost_usd=self.settings.cost_usd(usage.tokens_in, usage.tokens_out),
        )
