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


class AgentConfig(BaseModel):
    limits: Limits
    tools: ToolSettings
    providers: list[ProviderSettings] = Field(min_length=1)


def load_config(path: Path | None = None) -> AgentConfig:
    with open(path or DEFAULT_CONFIG, "rb") as fh:
        return AgentConfig.model_validate(tomllib.load(fh))
