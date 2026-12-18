"""Load runtime settings from config/agent.toml into typed objects."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "agent.toml"


class Limits(BaseModel):
    max_steps: int = Field(gt=0)
    max_tool_calls: int = Field(gt=0)
    max_seconds: float = Field(gt=0)
    max_cost_usd: float = Field(gt=0)


class ToolSettings(BaseModel):
    retries: int = Field(ge=0)
    retry_backoff_s: float = Field(ge=0)
    max_result_chars: int = Field(gt=0)


class ProviderSettings(BaseModel):
    name: str
    kind: Literal["anthropic", "openai_compatible"]
    model: str
    api_key_env: str
    max_tokens: int = Field(gt=0)
    timeout_s: float = Field(gt=0)
    price_in_per_mtok: float = Field(ge=0)
    price_out_per_mtok: float = Field(ge=0)
    effort: str = ""
    sdk_max_retries: int = 1
    refusal_fallback: Literal["default", ""] = ""
    base_url: str = ""
    base_url_env: str = ""

    def resolved_base_url(self) -> str:
        if self.base_url_env and os.environ.get(self.base_url_env):
            return os.environ[self.base_url_env]
        return self.base_url

    def cost_usd(self, tokens_in: int, tokens_out: int) -> float:
        return (tokens_in * self.price_in_per_mtok + tokens_out * self.price_out_per_mtok) / 1_000_000


class CrewSettings(BaseModel):
    max_revisions: int = Field(default=1, ge=0)
    plan_reminder: bool = True
    verifier: bool = True


class MemorySettings(BaseModel):
    enabled: bool = True
    path: str = "state/memory.json"
    max_notes: int = Field(default=500, gt=0)
    max_recall: int = Field(default=6, gt=0)
    min_overlap: int = Field(default=2, gt=0)

    def resolved_path(self) -> Path:
        p = Path(self.path)
        return p if p.is_absolute() else ROOT / p


class AutorunSettings(BaseModel):
    inbox: str = "state/inbox"
    outbox: str = "state/outbox.jsonl"
    approvals: str = "state/approvals.jsonl"
    interval_s: float = Field(default=30, gt=0)

    def resolve(self, value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else ROOT / p


class ScorecardSettings(BaseModel):
    max_total_usd: float = Field(default=10.0, gt=0)
    concurrency: int = Field(default=1, gt=0)


class AgentConfig(BaseModel):
    limits: Limits
    tools: ToolSettings
    providers: list[ProviderSettings] = Field(min_length=1)
    crew: CrewSettings = Field(default_factory=CrewSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    autorun: AutorunSettings = Field(default_factory=AutorunSettings)
    scorecard: ScorecardSettings = Field(default_factory=ScorecardSettings)


def load_config(path: Path | None = None) -> AgentConfig:
    with open(path or DEFAULT_CONFIG, "rb") as fh:
        return AgentConfig.model_validate(tomllib.load(fh))
