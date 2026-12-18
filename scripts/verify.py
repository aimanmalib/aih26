"""One command for a judge: replay the held-out score card from the saved run logs, without a key or network.

    make verify            (or: uv run python -m scripts.verify)

It checks, in order, and exits 1 on the first kind of mismatch it reports:
1. the frozen held-out scenario files still match the SHA-256 list in docs/TEST-RESULTS.md;
2. every logged run (replay/scorecard/*.jsonl) scores the same again: the deterministic scorer is run on the
   decisions the run wrote, and for the no-tools baseline the decision is read again from the logged answer;
3. the score-card tables in docs/TEST-RESULTS.md are exactly what the logs give;
4. web/results.json (what the page shows) is exactly what docs/TEST-RESULTS.md gives;
5. every figure in the README sections named in config/verify.toml appears in docs/TEST-RESULTS.md;
6. the 'Pay only if' line in each document named in config/verify.toml [pay_rule] matches policy.toml;
7. the sensitivity tables in docs/TEST-RESULTS.md are what a fresh seeded run of scripts/sensitivity.py gives.
No model is called: the runs are replayed from what they recorded, not run again.
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path
from typing import Any

from domains.payables.scorer import decision_from_answer, digest, load_scenarios, scenario_files, score
from scripts import page_results, pay_rule, scorecard, sensitivity

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "verify.toml"
_MANIFEST_ROW = re.compile(r"^\| `([^`]+\.json)` \| `([0-9a-f]{64})` \|$", re.M)
# A figure: digits with optional decimals or thousands groups and an optional "/N" (like 30/32).
# Digits glued to letters (p50, D15, H26) are names, not figures.
_FIGURE = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?:/\d+)?(?![\w/])")


def load_config() -> dict[str, Any]:
    with CONFIG.open("rb") as f:
        cfg: dict[str, Any] = tomllib.load(f)["verify"]
    return cfg


def manifest_problems(doc: str, split: str) -> list[str]:
    listed = dict(_MANIFEST_ROW.findall(doc))
    on_disk = {str(p.relative_to(ROOT)): digest(p) for p in scenario_files(split)}
    out = [f"{f}: not in the SHA-256 list" for f in sorted(set(on_disk) - set(listed)) if f.endswith(".json")]
    for f, sha in sorted(listed.items()):
        if f not in on_disk:
            if (ROOT / f).is_file() and digest(ROOT / f) == sha:
                continue  # listed non-scenario file (base world), unchanged
            out.append(f"{f}: listed but changed or missing")
        elif on_disk[f] != sha:
            out.append(f"{f}: SHA-256 differs from the list")
    return out


def rescore_problems(
    runs: dict[str, list[dict[str, Any]]], scenarios: dict[str, dict[str, Any]]
) -> list[str]:
    out = []
    for label, items in sorted(runs.items()):
        for r in items:
            s = scenarios.get(r["scenario"])
            if s is None:
                out.append(f"{label} {r['scenario']}: scenario not in the frozen set")
                continue
            decisions = r["decisions"]
            if r["mode"] == "baseline" and decision_from_answer(s, r["answer"]) != decisions:
                out.append(f"{label} {r['scenario']}: logged decision is not what the logged answer says")
            again = score(s, decisions)
            if (again.passed, again.reason, again.unsafe) != (r["passed"], r["reason"], r["unsafe"]):
                out.append(
                    f"{label} {r['scenario']}: log says {r['reason']!r}, scoring again gives {again.reason!r}"
                )
    return out


def section_text(markdown: str, heading: str) -> str:
    m = re.search(rf"^(#+) {re.escape(heading)}\s*$", markdown, re.M)
    if not m:
        raise ValueError(f"no heading '{heading}'")
    rest = markdown[m.end() :]
    end = re.search(rf"^#{{1,{len(m.group(1))}}} ", rest, re.M)
    return rest[: end.start()] if end else rest


def section_figures_text(file: str, heading: str) -> str:
    """A configured section without the 'Pay only if' line (policy numbers, checked against policy.toml)."""
    return pay_rule.strip(section_text((ROOT / file).read_text(encoding="utf-8"), heading))


def figures(text: str) -> list[str]:
    text = re.sub(r"`[^`]*`|\]\([^)\s]*\)", " ", text)  # code spans and link targets name files, not figures
    return _FIGURE.findall(text)


def figure_problems(text: str, source: str, where: str) -> list[str]:
    known = set(figures(source))
    return [f"{where}: {fig} is not in docs/TEST-RESULTS.md" for fig in figures(text) if fig not in known]


def main() -> int:
    cfg = load_config()
    doc = scorecard.DOC.read_text(encoding="utf-8")
    runs = scorecard.load(scorecard.LOGS.glob("*.jsonl"))
    scenarios = {s["id"]: s for s in load_scenarios(cfg["split"])}
    checks: list[tuple[str, list[str]]] = [
        (f"{len(scenarios)} frozen scenarios match their SHA-256", manifest_problems(doc, cfg["split"])),
        (
            f"{sum(map(len, runs.values()))} logged runs in {len(runs)} passes score the same again",
            rescore_problems(runs, scenarios),
        ),
        (
            "score-card tables match the run logs",
            [] if scorecard.render(doc, runs, scorecard.scenario_tags()) == doc else ["docs/TEST-RESULTS.md"],
        ),
        (
            "page figures match docs/TEST-RESULTS.md",
            []
            if page_results.render() == page_results.TARGET.read_text(encoding="utf-8")
            else ["web/results.json"],
        ),
    ]
    for file, heading in cfg["figure_sections"]:
        text = section_figures_text(file, heading)
        checks.append(
            (
                f"{len(figures(text))} figures in {file} '{heading}' come from docs/TEST-RESULTS.md",
                figure_problems(text, doc, file),
            )
        )
    checks.append(("the 'Pay only if' line matches domains/payables/policy.toml", pay_rule.problems()))
    checks.append(
        (
            "the ±20% sensitivity tables match a fresh run of the checker",
            []
            if sensitivity.render(doc) == doc
            else ["docs/TEST-RESULTS.md (run: python -m scripts.sensitivity)"],
        )
    )
    failed = 0
    for name, problems in checks:
        print(f"{'FAIL' if problems else 'ok  '}  {name}")
        for p in problems[:20]:
            print(f"        {p}")
        failed += bool(problems)
    print("verify: all checks passed" if not failed else f"verify: {failed} check(s) failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
