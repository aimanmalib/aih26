"""Copy the measured tables the page shows out of docs/TEST-RESULTS.md into web/results.json.

docs/TEST-RESULTS.md is the only source of figures; the page never types a number itself. Which sections are
shown is set in config/server.toml ([page] results_sections). A test fails when the JSON is stale, so after
editing TEST-RESULTS run: uv run python -m scripts.page_results
"""

from __future__ import annotations

import json
import re
import sys
from itertools import takewhile
from pathlib import Path
from typing import Any

from api.settings import CostSection, load_server_config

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
    """A table cell. Figures stay as measured; words carry an i18n message id for the page.

    The id has the form proof.<col|row|word|note>.<slug>.
    """
    if NUMERIC.match(text):
        return {"text": text, "num": True}
    return {"text": text, "msg": f"proof.{kind}.{slug(text)}"}


def i18n_keys(out: dict[str, Any]) -> dict[str, str]:
    """Every i18n key the page needs for these sections, with the English source text it stands for."""
    keys: dict[str, str] = {}
    for s in out["sections"]:
        cells = [*s["columns"], *(c for row in s["rows"] for c in row), *([s["note"]] if s["note"] else [])]
        for c in cells:
            if "msg" not in c:
                continue
            if keys.setdefault(c["msg"], c["text"]) != c["text"]:
                raise ValueError(
                    f"two different texts share {c['msg']}: {keys[c['msg']]!r} and {c['text']!r}"
                )
    return keys


def section(markdown: str, title: str) -> dict[str, Any]:
    """One '## title' section: its first table and its last paragraph (the caveat that goes with it)."""
    m = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", markdown, re.S | re.M)
    if not m:
        raise ValueError(f"TEST-RESULTS.md has no section '## {title}'")
    lines = m.group(1).splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.startswith("|")), len(lines))
    rows = list(takewhile(lambda ln: ln.startswith("|"), lines[start:]))  # the first table only
    if len(rows) < 3:
        raise ValueError(f"section '{title}' has no table")
    prose = re.sub(r"<!--.*?-->", "", "\n".join(ln for ln in lines if not ln.startswith("|")), flags=re.S)
    paragraphs = [p for p in prose.split("\n\n") if p.strip()]
    sid = slug(title)
    note = _plain(" ".join(paragraphs[-1].split())) if paragraphs else ""
    return {
        "id": sid,
        "title": title,
        "columns": [{"text": c, "msg": f"proof.col.{slug(c)}"} for c in _cells(rows[0])],
        "rows": [[_cell(c, "row" if i == 0 else "word") for i, c in enumerate(_cells(r))] for r in rows[2:]],
        "note": {"text": note, "msg": f"proof.note.{sid}"} if note else None,
    }


def _inr(usd: float, fx: CostSection | None) -> float | None:
    return round(usd * fx.usd_inr, 2) if fx else None


def unit_cost(
    sections: list[dict[str, Any]], title: str, column: str, fx: CostSection | None = None
) -> dict[str, Any] | None:
    """Lowest and highest measured cost per invoice, from one column of one section, also in rupees."""
    if not title:
        return None
    found = next((s for s in sections if s["title"] == title), None)
    names = [c["text"] for c in found["columns"]] if found else []
    if found is None or column not in names:
        raise ValueError(f"unit cost: no column '{column}' in section '{title}'")
    i = names.index(column)
    values = [float(r[i]["text"]) for r in found["rows"]]
    lo, hi = min(values), max(values)
    return {
        "min": lo,
        "max": hi,
        "runs": len(values),
        "section": found["id"],
        "min_inr": _inr(lo, fx),
        "max_inr": _inr(hi, fx),
    }


# Score-card columns (written by scripts/scorecard.py) that the cost quotes and the scale line read.
CARD_COLUMNS = ("Configuration", "Pass", "Cost per task (USD, median)", "Slow-tail seconds", "Runs at once")


def _card_rows(sections: list[dict[str, Any]]) -> list[dict[str, str]]:
    for s in sections:
        names = [c["text"] for c in s["columns"]]
        if all(c in names for c in CARD_COLUMNS):
            return [{n: r[names.index(n)]["text"] for n in CARD_COLUMNS} for r in s["rows"]]
    raise ValueError(f"no section on the page has the score-card columns {CARD_COLUMNS}")


def quotes(sections: list[dict[str, Any]], fx: CostSection) -> dict[str, Any]:
    """Median cost per invoice of the configurations the page names ([cost] quote_rows), in USD and rupees."""
    rows = _card_rows(sections) if fx.quote_rows else []
    out = {}
    for name, config in fx.quote_rows.items():
        usd = [float(r[CARD_COLUMNS[2]]) for r in rows if r["Configuration"] == config]
        if not usd:
            raise ValueError(f"cost quote '{name}': no score-card row '{config}'")
        out[name] = {
            "min": min(usd),
            "max": max(usd),
            "min_inr": _inr(min(usd), fx),
            "max_inr": _inr(max(usd), fx),
        }
    return out


def scale(sections: list[dict[str, Any]], fx: CostSection) -> list[dict[str, Any]]:
    """Slow-tail seconds and runs at once of the passes the scale line compares ([cost] scale_passes)."""
    rows = {r["Pass"]: r for r in _card_rows(sections)} if fx.scale_passes else {}
    missing = [p for p in fx.scale_passes if p not in rows]
    if missing:
        raise ValueError(f"scale line: no score-card pass {missing}")
    return [
        {"runs_at_once": int(rows[p]["Runs at once"]), "p95": float(rows[p]["Slow-tail seconds"])}
        for p in fx.scale_passes
    ]


def build(
    markdown: str,
    titles: list[str],
    cost_section: str = "",
    cost_column: str = "",
    fx: CostSection | None = None,
) -> dict[str, Any]:
    sections = [section(markdown, t) for t in titles]
    out: dict[str, Any] = {
        "source": "docs/TEST-RESULTS.md",
        "sections": sections,
        "unit_cost": unit_cost(sections, cost_section, cost_column, fx),
    }
    if fx:
        out["fx"] = {
            "usd_inr": fx.usd_inr,
            "date": fx.usd_inr_date,
            "source": fx.usd_inr_source,
            "url": fx.usd_inr_url,
        }
        out["quotes"] = quotes(sections, fx)
        out["scale"] = scale(sections, fx)
    return out


def render() -> str:
    cfg = load_server_config()
    page = cfg.page
    out = build(
        SOURCE.read_text(encoding="utf-8"),
        page.results_sections,
        page.unit_cost_section,
        page.unit_cost_column,
        cfg.cost,
    )
    return json.dumps(out, ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    TARGET.write_text(render(), encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
