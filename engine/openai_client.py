"""A second provider over an OpenAI-compatible chat-completions endpoint (used here for Google Gemini)."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from typing import Any

import httpx

from engine.config import ProviderSettings
from engine.messages import Message, ModelReply, ToolCall, ToolSpec, Usage
from engine.model_client import ProviderError, is_retryable_status

_STOP = {"stop": "end", "tool_calls": "tool_use", "length": "max_tokens", "content_filter": "refusal"}


def to_wire(system: str, messages: Sequence[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        if m.role == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": m.text}
            if m.tool_calls:
                msg["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                    }
                    for c in m.tool_calls
                ]
            out.append(msg)
        else:
            for r in m.tool_results:
                body = ("ERROR: " if r.is_error else "") + r.content
                out.append({"role": "tool", "tool_call_id": r.call_id, "content": body})
            if m.text:
                out.append({"role": "user", "content": m.text})
    return out


class OpenAICompatibleClient:
    def __init__(self, settings: ProviderSettings, http: httpx.Client | None = None) -> None:
        self.settings = settings
        self.name = settings.name
        self.model = settings.model
        self._http = http or httpx.Client(timeout=settings.timeout_s)

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> ModelReply:
        s = self.settings
        body: dict[str, Any] = {
            "model": s.model,
            "stream": False,
            "max_tokens": s.max_tokens,
            "messages": to_wire(system, messages),
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {"name": t.name, "description": t.description, "parameters": t.input_schema},
                }
                for t in tools
            ]
        url = s.resolved_base_url().rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {os.environ.get(s.api_key_env, '')}"}
        try:
            resp = self._http.post(url, json=body, headers=headers)
        except httpx.TimeoutException as err:
            raise ProviderError(self.name, "timeout", retryable=True) from err
        except httpx.TransportError as err:
            raise ProviderError(self.name, "connection error", retryable=True) from err
        if resp.status_code != 200:
            # Gateways report upstream quota or cooldown as 403; treat it as retryable so the run moves on.
            retry = is_retryable_status(resp.status_code) or resp.status_code == 403
            detail = resp.text[:200].replace("\n", " ")
            raise ProviderError(
                self.name, f"HTTP {resp.status_code}: {detail}", retryable=retry, status=resp.status_code
            )
        try:
            data = resp.json()
            choice = data["choices"][0]
        except (ValueError, KeyError, IndexError) as err:
            raise ProviderError(self.name, "malformed response", retryable=True) from err
        return self._reply(data, choice)

    def _reply(self, data: dict[str, Any], choice: dict[str, Any]) -> ModelReply:
        msg = choice.get("message") or {}
        calls: list[ToolCall] = []
        for i, c in enumerate(msg.get("tool_calls") or []):
            fn = c.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {"_unparsed": fn.get("arguments")}
            calls.append(
                ToolCall(
                    id=c.get("id") or f"call_{i}",
                    name=fn.get("name", ""),
                    arguments=args if isinstance(args, dict) else {"value": args},
                )
            )
        u = data.get("usage") or {}
        usage = Usage(
            tokens_in=int(u.get("prompt_tokens") or 0), tokens_out=int(u.get("completion_tokens") or 0)
        )
        stop = "tool_use" if calls else _STOP.get(str(choice.get("finish_reason")), "end")
        return ModelReply(
            message=Message(role="assistant", text=msg.get("content") or "", tool_calls=calls),
            stop=stop,  # type: ignore[arg-type]
            usage=usage,
            provider=self.name,
            model=str(data.get("model") or self.model),
            cost_usd=self.settings.cost_usd(usage.tokens_in, usage.tokens_out),
        )
