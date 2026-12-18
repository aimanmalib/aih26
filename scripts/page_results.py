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


NUMERIC = re.compile(r"^[\d.,/–\-$₹% ]+$")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _cell(text: str, kind: str) -> dict[str, Any]:
    """A table cell. Figures stay as measured; words carry an i18n key (proof.<kind>.<slug>) for the page."""
    if NUMERIC.match(text):
        return {"text": text, "num": True}
    return {"text": text, "key": f"proof.{kind}.{slug(text)}"}


def i18n_keys(out: dict[str, Any]) -> dict[str, str]:
    """Every i18n key the page needs for these sections, with the English source text it stands for."""
    keys: dict[str, str] = {}
    for s in out["sections"]:
        cells = [*s["columns"], *(c for row in s["rows"] for c in row), *([s["note"]] if s["note"] else [])]
        for c in cells:
            if "key" not in c:
                continue
            if keys.setdefault(c["key"], c["text"]) != c["text"]:
                raise ValueError(
                    f"two different texts share {c['key']}: {keys[c['key']]!r} and {c['text']!r}"
                )
    return keys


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
    sid = slug(title)
    note = _plain(" ".join(paragraphs[-1].split())) if paragraphs else ""
    return {
        "id": sid,
        "title": title,
        "columns": [{"text": c, "key": f"proof.col.{slug(c)}"} for c in _cells(rows[0])],
        "rows": [[_cell(c, "row" if i == 0 else "cell") for i, c in enumerate(_cells(r))] for r in rows[2:]],
        "note": {"text": note, "key": f"proof.note.{sid}"} if note else None,
    }


def unit_cost(sections: list[dict[str, Any]], title: str, column: str) -> dict[str, Any] | None:
    """Lowest and highest measured cost per invoice, from one column of one section."""
    if not title:
        return None
    found = next((s for s in sections if s["title"] == title), None)
    names = [c["text"] for c in found["columns"]] if found else []
    if found is None or column not in names:
        raise ValueError(f"unit cost: no column '{column}' in section '{title}'")
    i = names.index(column)
    values = [float(r[i]["text"]) for r in found["rows"]]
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
