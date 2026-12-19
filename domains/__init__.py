"""Domain layer. Each domain folder provides tools, data, a system prompt and example inputs."""

from __future__ import annotations

import importlib
import json
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from engine.checker import Checker
from engine.config import AgentConfig
from engine.crew import Crew, CrewHooks
from engine.memory import MemoryStore
from engine.model_client import ModelClient
from engine.tools import ToolRegistry

ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Domain:
    name: str
    system_prompt: str
    examples: list[dict[str, Any]]

    def new_world(self, patch: dict[str, Any] | None = None) -> dict[str, Any]:
        mod = importlib.import_module(f"domains.{self.name}.tools")
        world: dict[str, Any] = mod.load_world(patch)
        return world

    def registry(self, world: dict[str, Any]) -> ToolRegistry:
        mod = importlib.import_module(f"domains.{self.name}.tools")
        reg: ToolRegistry = mod.build_registry(world)
        return reg

    def checker(self) -> Checker:
        """The domain's write rules, when it has any; otherwise a checker that allows every write."""
        mod = importlib.import_module(f"domains.{self.name}.tools")
        build = getattr(mod, "checker", None)
        made: Checker = build() if build else Checker()
        return made

    def person(self) -> ModuleType | None:
        """The domain's module for a person's answer to a run that sent them an invoice (awaiting, decide)."""
        name = f"domains.{self.name}.person"
        try:
            return importlib.import_module(name)
        except ModuleNotFoundError as err:
            if err.name != name:
                raise
            return None

    def crew_hooks(self, **options: Any) -> CrewHooks:
        mod = importlib.import_module(f"domains.{self.name}.crew")
        made: CrewHooks = mod.hooks(**options)
        return made

    def crew(
        self,
        world: dict[str, Any],
        config: AgentConfig,
        clients: list[ModelClient] | dict[str, list[ModelClient]],
        memory: MemoryStore,
        **hook_options: Any,
    ) -> Crew:
        """Planner, executor and verifier over this domain's tools, for one world."""
        return Crew(
            config=config,
            clients=clients,
            registry=self.registry(world),
            executor_prompt=self.system_prompt,
            hooks=self.crew_hooks(**hook_options),
            memory=memory,
            checker=self.checker(),
        )


def load_domain(name: str) -> Domain:
    folder = ROOT / name
    if not (folder / "tools.py").is_file():
        raise ValueError(f"unknown domain: {name}")
    prompt = (folder / "prompt.md").read_text(encoding="utf-8")
    examples = json.loads((folder / "data" / "examples.json").read_text(encoding="utf-8"))
    return Domain(name=name, system_prompt=prompt, examples=examples)
