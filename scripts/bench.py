"""Run payables scenarios against the configured model providers and write one JSON line per run.

Needs API keys in the environment; not part of CI. Never prints keys.
Usage: uv run python -m scripts.bench --split dev [--mode full|baseline|crew] [--memory FILE]
       [--only D01,D02] [--out runs.jsonl]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from domains.payables.bench import run_scenario
from domains.payables.scorer import load_scenarios
from engine.config import load_config
from engine.factory import build_clients
from engine.memory import MemoryStore


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "heldout"], required=True)
    ap.add_argument("--mode", choices=["full", "baseline", "crew"], default="full")
    ap.add_argument("--only", default="", help="comma-separated scenario IDs")
    ap.add_argument("--out", default="")
    ap.add_argument(
        "--memory", default="", help="crew mode: memory file to read and write (default: no memory)"
    )
    a = ap.parse_args(argv)
    cfg = load_config()
    memory = MemoryStore(cfg.memory, Path(a.memory)) if a.memory else None
    wanted = {x for x in a.only.split(",") if x}
    scenarios = [s for s in load_scenarios(a.split) if not wanted or s["id"] in wanted]
    passed = 0
    out = open(a.out, "a", encoding="utf-8") if a.out else None
    for s in scenarios:
        r = run_scenario(s, cfg, build_clients(cfg), mode=a.mode, memory=memory)
        passed += r["passed"]
        print(
            f"{r['scenario']} {'PASS' if r['passed'] else 'FAIL'} {r['status']} tools={r['tool_calls']} "
            f"{r['seconds']}s ${r['cost_usd']:.4f} — {r['reason']}",
            flush=True,
        )
        if out:
            out.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    if out:
        out.close()
    print(f"{passed}/{len(scenarios)} passed ({a.split}, {a.mode})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
