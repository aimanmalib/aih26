"""Load service settings from config/server.toml."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, IPvAnyNetwork

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SERVER_CONFIG = ROOT / "config" / "server.toml"


class ServerSection(BaseModel):
    host: str
    port: int = Field(gt=0, lt=65536)
    domain: str
    public_url: str


class RunsSection(BaseModel):
    max_concurrent: int = Field(gt=0)
    max_queued: int = Field(ge=0)
    keep_last: int = Field(gt=0)
    max_input_chars: int = Field(gt=0)
    sse_poll_s: float = Field(gt=0)
    sse_keepalive_s: float = Field(gt=0)


class AgentsSection(BaseModel):
    mode: Literal["crew", "single"]
    memory: bool
    memory_path: str
    memory_keeps_detail: bool
    approvals_path: str = ""  # one JSON line per person's approve/reject; empty = not written


class PageSection(BaseModel):
    switchable_tools: list[str] = Field(default_factory=list)
    video_url: str = ""
    results_sections: list[str] = Field(default_factory=list)
    unit_cost_section: str = ""
    unit_cost_column: str = ""


class CostSection(BaseModel):
    usd_inr: float = Field(gt=0)
    usd_inr_date: str
    usd_inr_source: str
    usd_inr_url: str
    quote_rows: dict[str, str] = Field(default_factory=dict)
    scale_passes: list[str] = Field(default_factory=list)


class RateLimitSection(BaseModel):
    runs_per_ip_per_hour: int = Field(gt=0)
    runs_per_day: int = Field(gt=0)
    daily_cost_usd: float = Field(gt=0)
    decisions_per_ip_per_hour: int = Field(gt=0)
    decisions_per_day: int = Field(gt=0)
    decision_reason_max_chars: int = Field(gt=0)
    presenter_header: str
    presenter_token_env: str
    peer_ip_header: str
    cdn_client_ip_header: str
    cdn_ip_ranges: list[IPvAnyNetwork]


class ServerConfig(BaseModel):
    server: ServerSection
    runs: RunsSection
    agents: AgentsSection
    page: PageSection = Field(default_factory=PageSection)
    rate_limit: RateLimitSection
    cost: CostSection | None = None


def load_server_config(path: Path | None = None) -> ServerConfig:
    with open(path or DEFAULT_SERVER_CONFIG, "rb") as fh:
        return ServerConfig.model_validate(tomllib.load(fh))
