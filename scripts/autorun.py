"""Self-running mode: work every invoice dropped in the inbox, with no person in the loop except approvals.

Needs API keys in the environment. Never prints keys. Paths and poll interval: config/agent.toml [autorun].
Usage: uv run python -m scripts.autorun [--once] [--domain payables]
"""

from __future__ import annotations

import argparse
import sys

from domains import load_domain
from engine.autorun import Autorun
from engine.config import load_config
from engine.factory import build_clients
from engine.memory import MemoryStore


def build(domain_name: str) -> Autorun:
    cfg = load_config()
    domain = load_domain(domain_name)
    memory = MemoryStore(cfg.memory)
    return Autorun(
        settings=cfg.autorun,
        make_crew=lambda world: domain.crew(world, cfg, build_clients(cfg), memory),
        new_state=lambda: domain.new_world(),
        decisions=lambda world: list(world.get("decisions", [])),
        needs_person=lambda d: d.get("status") == "approval_requested",
    )


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="work the inbox once and exit")
    ap.add_argument("--domain", default="payables")
    a = ap.parse_args(argv)
    runner = build(a.domain)
    if a.once:
        for row in runner.once():
            print(
                f"{row['file']} {row['status']} {row['verdict']} decisions={len(row['decisions'])}",
                flush=True,
            )
        return 0
    runner.watch()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
