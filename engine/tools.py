"""Typed tool registry: each tool declares a Pydantic input model, which becomes its JSON Schema."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from engine.messages import ToolSpec


class ToolFailure(Exception):
    """Raised by a tool for a failure the model should see. `transient` failures are retried first."""

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


Handler = Callable[[Any], Any]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Handler
    writes: bool = False  # changes the world: must pass the checker first
    fallback: str | None = None  # tool to try when this one keeps failing

    def spec(self) -> ToolSpec:
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return ToolSpec(name=self.name, description=self.description, input_schema=schema)

    def parse(self, arguments: dict[str, Any]) -> BaseModel:
        return self.input_model.model_validate(arguments)


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        for t in tools or []:
            self.add(t)

    def add(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool name: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def tools(self) -> list[Tool]:
        return list(self._tools.values())

    def read_only(self) -> ToolRegistry:
        """The same tools without the ones that write (and without fallbacks pointing at writers)."""
        return ToolRegistry([t for t in self._tools.values() if not t.writes])

    def names(self) -> list[str]:
        return list(self._tools)

    def specs(self, enabled: set[str] | None = None) -> list[ToolSpec]:
        return [t.spec() for n, t in self._tools.items() if enabled is None or n in enabled]


def validation_message(err: ValidationError) -> str:
    parts = [f"{'.'.join(str(x) for x in e['loc']) or 'input'}: {e['msg']}" for e in err.errors()]
    return "invalid arguments: " + "; ".join(parts)
