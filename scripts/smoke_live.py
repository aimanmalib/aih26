"""One real call per configured provider with a single toy tool. Needs API keys in the environment.

Not part of CI. Prints provider, status, tool calls and cost; never prints keys.
Usage: uv run python -m scripts.smoke_live [provider-name ...]
       uv run python -m scripts.smoke_live --failover gemini workers-ai   (one run, providers in that order)
"""

from __future__ import annotations

import sys

from pydantic import BaseModel

from engine.config import load_config
from engine.factory import build_clients
from engine.loop import Agent
from engine.tools import Tool, ToolRegistry


class CityArgs(BaseModel):
    city: str


def local_time(a: CityArgs) -> dict[str, str]:
    return {"city": a.city, "timezone": "Asia/Kolkata", "local_time": "14:05"}


def main(names: list[str]) -> int:
    cfg = load_config()
    registry = ToolRegistry([Tool("local_time", "Current local time in a city.", CityArgs, local_time)])
    clients = {c.name: c for c in build_clients(cfg)}
    if names and names[0] == "--failover":
        groups = [[clients[n] for n in names[1:]]]
    else:
        groups = [[c] for n, c in clients.items() if not names or n in names]
    worst = 0
    for group in groups:
        agent = Agent(cfg, list(group), registry, "Use the tools. Answer in one short sentence.")
        res = agent.run("What time is it in Pune right now?")
        for step in res.trace.steps:
            if step.kind == "failover":
                print(f"  failover {step.name}: {step.error[:120]}")
        label = "->".join(c.name for c in group)
        print(
            f"{label}: status={res.status} tool_calls={res.tool_calls} "
            f"cost_usd={res.cost_usd:.5f} seconds={res.seconds:.1f} answer={res.answer[:80]!r}"
        )
        errors = [s.error for s in res.trace.steps if s.error]
        if errors:
            print(f"  last error: {errors[-1][:200]}")
        worst = worst or (0 if res.status == "done" else 1)
    return worst


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
