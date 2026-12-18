"""Run payables scenarios against the configured model providers and write one JSON line per run.

Needs API keys in the environment; not part of CI. Never prints keys.
Usage: uv run python -m scripts.bench --split dev [--mode full|baseline|crew] [--memory FILE]
       [--no-verifier] [--no-checker] [--concurrency N] [--only D01,D02] [--out runs.jsonl] [--label NAME]

A pass stops starting new runs once its spend reaches `[scorecard] max_total_usd` in config/agent.toml;
skipped scenarios are listed, never scored as failures. A memory pass always runs one scenario at a time,
because each run may recall notes written by the runs before it.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from domains.payables.bench import run_scenario
from domains.payables.scorer import load_scenarios
from engine.config import AgentConfig, load_config
from engine.factory import build_clients
from engine.memory import MemoryStore


def configure(cfg: AgentConfig, no_verifier: bool) -> AgentConfig:
    if not no_verifier:
        return cfg
    return cfg.model_copy(update={"crew": cfg.crew.model_copy(update={"verifier": False})})


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "heldout"], required=True)
    ap.add_argument("--mode", choices=["full", "baseline", "crew"], default="full")
    ap.add_argument("--only", default="", help="comma-separated scenario IDs")
    ap.add_argument("--out", default="")
    ap.add_argument("--label", default="", help="pass name written on every line (e.g. crew-memory-1)")
    ap.add_argument(
        "--memory", default="", help="crew mode: memory file to read and write (default: no memory)"
    )
    ap.add_argument("--no-verifier", action="store_true", help="crew mode ablation: skip the verifier")
    ap.add_argument(
        "--no-checker", action="store_true", help="full/crew ablation: write tools run with no checker rules"
    )
    ap.add_argument("--concurrency", type=int, default=0, help="runs at once (default: config)")
    a = ap.parse_args(argv)
    cfg = configure(load_config(), a.no_verifier)
    memory = MemoryStore(cfg.memory, Path(a.memory)) if a.memory else None
    workers = 1 if memory else (a.concurrency or cfg.scorecard.concurrency)
    wanted = {x for x in a.only.split(",") if x}
    scenarios = [s for s in load_scenarios(a.split) if not wanted or s["id"] in wanted]
    cap = cfg.scorecard.max_total_usd
    lock = threading.Lock()
    spent = 0.0
    skipped: list[str] = []
    out = open(a.out, "a", encoding="utf-8") if a.out else None

    def one(s: dict[str, Any]) -> dict[str, Any] | None:
        nonlocal spent
        with lock:
            if spent >= cap:
                skipped.append(s["id"])
                return None
        started = time.time()
        r = run_scenario(s, cfg, build_clients(cfg), mode=a.mode, memory=memory, use_checker=not a.no_checker)
        r.update(label=a.label, split=a.split, concurrency=workers, started_utc=round(started, 3))
        r["verifier"] = cfg.crew.verifier if a.mode == "crew" else None
        r["memory"] = bool(memory)
        with lock:
            spent += r["cost_usd"]
            print(
                f"{r['scenario']} {'PASS' if r['passed'] else 'FAIL'} {r['status']} tools={r['tool_calls']} "
                f"{r['seconds']}s ${r['cost_usd']:.4f} — {r['reason']}",
                flush=True,
            )
            if out:
                out.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
                out.flush()
        return r

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = [r for r in pool.map(one, scenarios) if r]
    if out:
        out.close()
    passed = sum(r["passed"] for r in results)
    print(f"{passed}/{len(results)} passed ({a.split}, {a.mode}, {a.label or '-'}) ${spent:.2f}")
    if skipped:
        print(f"skipped at the ${cap:.2f} cap: {','.join(sorted(skipped))}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
