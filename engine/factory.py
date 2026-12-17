"""Build the configured model clients (in failover order) from config/agent.toml."""

from __future__ import annotations

from engine.anthropic_client import AnthropicClient
from engine.config import AgentConfig
from engine.model_client import ModelClient
from engine.openai_client import OpenAICompatibleClient


def build_clients(config: AgentConfig) -> list[ModelClient]:
    clients: list[ModelClient] = []
    for p in config.providers:
        if p.kind == "anthropic":
            clients.append(AnthropicClient(p))
        else:
            clients.append(OpenAICompatibleClient(p))
    return clients
