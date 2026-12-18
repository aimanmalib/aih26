"""Copy the measured tables the page shows out of docs/TEST-RESULTS.md into web/results.json.

docs/TEST-RESULTS.md is the only source of figures; the page never types a number itself. Which sections are
shown is set in config/server.toml ([page] results_sections). A test fails when the JSON is stale, so after
editing TEST-RESULTS run: uv run python -m scripts.page_results
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from api.settings import load_server_config

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "TEST-RESULTS.md"
TARGET = ROOT / "web" / "results.json"


def _plain(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # [label](url) -> label
    text = re.sub(r"<(https?://[^>]+)>", r"\1", text)
    return text.replace("`", "").replace("**", "").strip()


def _cells(line: str) -> list[str]:
    return [_plain(c) for c in line.strip().strip("|").split("|")]


def section(markdown: str, title: str) -> dict[str, Any]:
    """One '## title' section: its first table and its last paragraph (the caveat that goes with it)."""
    m = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", markdown, re.S | re.M)
    if not m:
        raise ValueError(f"TEST-RESULTS.md has no section '## {title}'")
    lines = m.group(1).splitlines()
    rows = [ln for ln in lines if ln.startswith("|")]
    if len(rows) < 3:
        raise ValueError(f"section '{title}' has no table")
    prose = "\n".join(ln for ln in lines if not ln.startswith("|"))
    paragraphs = [p for p in prose.split("\n\n") if p.strip()]
    return {
        "id": re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-"),
        "title": title,
        "columns": _cells(rows[0]),
        "rows": [_cells(r) for r in rows[2:]],
        "note": _plain(" ".join(paragraphs[-1].split())) if paragraphs else "",
    }


def unit_cost(sections: list[dict[str, Any]], title: str, column: str) -> dict[str, Any] | None:
    """Lowest and highest measured cost per invoice, from one column of one section."""
    if not title:
        return None
    found = next((s for s in sections if s["title"] == title), None)
    if found is None or column not in found["columns"]:
        raise ValueError(f"unit cost: no column '{column}' in section '{title}'")
    i = found["columns"].index(column)
    values = [float(r[i]) for r in found["rows"]]
    return {"min": min(values), "max": max(values), "runs": len(values), "section": found["id"]}


def build(markdown: str, titles: list[str], cost_section: str = "", cost_column: str = "") -> dict[str, Any]:
    sections = [section(markdown, t) for t in titles]
    return {
        "source": "docs/TEST-RESULTS.md",
        "sections": sections,
        "unit_cost": unit_cost(sections, cost_section, cost_column),
    }


def render() -> str:
    page = load_server_config().page
    out = build(
        SOURCE.read_text(encoding="utf-8"),
        page.results_sections,
        page.unit_cost_section,
        page.unit_cost_column,
    )
    return json.dumps(out, ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    TARGET.write_text(render(), encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
