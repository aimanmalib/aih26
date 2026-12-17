"""Load service settings from config/server.toml."""

from __future__ import annotations

import tomllib
from pathlib import Path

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


class RateLimitSection(BaseModel):
    runs_per_ip_per_hour: int = Field(gt=0)
    runs_per_day: int = Field(gt=0)
    presenter_header: str
    presenter_token_env: str
    peer_ip_header: str
    cdn_client_ip_header: str
    cdn_ip_ranges: list[IPvAnyNetwork]


class ServerConfig(BaseModel):
    server: ServerSection
    runs: RunsSection
    rate_limit: RateLimitSection


def load_server_config(path: Path | None = None) -> ServerConfig:
    with open(path or DEFAULT_SERVER_CONFIG, "rb") as fh:
        return ServerConfig.model_validate(tomllib.load(fh))
