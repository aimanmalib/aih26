"""The architecture diagrams follow the code: tool names, files, symbols and quoted scores must exist."""

from __future__ import annotations

import re
from pathlib import Path

from domains.payables.tools import build_registry, load_world

ROOT = Path(__file__).resolve().parent.parent
ARCH = ROOT / "docs" / "ARCHITECTURE.md"
README = ROOT / "README.md"
README_MS = ROOT / "README.ms.md"
RESULTS = ROOT / "docs" / "TEST-RESULTS.md"
MERMAID_BLOCK = re.compile(r"```mermaid\n(.*?)```", re.S)
SNAKE = re.compile(r"\b[a-z]+(?:_[a-z]+)+\b")
# engine/memory.py MemoryStore.recall  ·  engine/loop.py Agent.run
CODE_REF = re.compile(r"\b((?:engine|domains|api|scripts|web)/[\w/]+\.py)(?:\s+(\w+)(?:\.(\w+))?)?")
EXTRA_TOOLS = {"update_plan"}  # added by the crew from engine/plan.py, not by the payables registry


def _tools() -> set[str]:
    return set(build_registry(load_world()).names()) | EXTRA_TOOLS


def _blocks(path: Path) -> list[str]:
    return MERMAID_BLOCK.findall(path.read_text(encoding="utf-8"))


def tool_names_in_diagrams(blocks: list[str], tools: set[str]) -> set[str]:
    """Identifiers that look like a tool (same verb as a real tool) but are not one."""
    verbs = {t.split("_", 1)[0] for t in tools}
    seen = {w for b in blocks for w in SNAKE.findall(b) if w.split("_", 1)[0] in verbs}
    return seen - tools


def missing_code_refs(blocks: list[str]) -> list[str]:
    """`path.py Symbol.method` in a diagram: the file exists and defines the symbol."""
    missing = []
    for block in blocks:
        for path, sym, meth in CODE_REF.findall(block):
            f = ROOT / path
            if not f.is_file():
                missing.append(path)
                continue
            src = f.read_text(encoding="utf-8")
            if sym and sym[0].isupper() and not re.search(rf"^class {sym}\b", src, re.M):
                missing.append(f"{path} {sym}")
            if meth and not re.search(rf"^\s+def {meth}\b", src, re.M):
                missing.append(f"{path} {sym}.{meth}")
    return missing


def test_both_documents_draw_diagrams_and_readme_links_the_architecture() -> None:
    assert len(_blocks(ARCH)) >= 3
    assert _blocks(README)
    assert "docs/ARCHITECTURE.md" in README.read_text(encoding="utf-8")


def test_tool_table_lists_exactly_the_registered_tools() -> None:
    text = ARCH.read_text(encoding="utf-8")
    table = set(re.findall(r"^\| `(\w+)` \| (?:read|write|plan) \|", text, re.M))
    assert table == _tools()


def test_every_tool_named_in_a_diagram_is_registered() -> None:
    tools = _tools()
    blocks = _blocks(ARCH) + _blocks(README) + _blocks(README_MS)
    assert {"schedule_payment", "update_plan"} <= {w for b in blocks for w in SNAKE.findall(b)}
    assert tool_names_in_diagrams(blocks, tools) == set()


def test_a_renamed_tool_in_a_diagram_is_caught() -> None:
    blocks = [b.replace("schedule_payment", "schedule_transfer") for b in _blocks(README)]
    assert tool_names_in_diagrams(blocks, _tools()) == {"schedule_transfer"}


def test_files_and_symbols_named_in_diagrams_exist() -> None:
    blocks = _blocks(ARCH) + _blocks(README) + _blocks(README_MS)
    assert CODE_REF.search("".join(blocks))
    assert missing_code_refs(blocks) == []
    wrong = "engine/memory.py MemoryStore.forget"
    assert missing_code_refs([f"X[{wrong}]"]) == [wrong]


def _scorecard() -> dict[str, list[str]]:
    text = RESULTS.read_text(encoding="utf-8")
    body = text.split("<!-- scorecard:begin -->", 1)[1].split("<!-- scorecard:end -->", 1)[0]
    rows = {}
    for line in body.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) > 2 and cells[1].startswith("`"):
            rows[cells[1].strip("`")] = cells
    return rows


def test_why_three_roles_quotes_the_score_card() -> None:
    card = _scorecard()
    section = ARCH.read_text(encoding="utf-8").split("## Why three roles", 1)[1].split("\n## ", 1)[0]
    cell = r" \| ([^|]+)"
    rows = re.findall(r"^\| [^|]*\(`([\w-]+)`\)" + cell * 4 + r" \|$", section, re.M)
    assert {r[0] for r in rows} >= {"agent-full", "crew-memory-1"}
    for name, passed, unsafe, median_s, cost in rows:
        # score card: Configuration, Pass, Passed, Unsafe, Tool calls, Median s, Slow tail, Cost, At once
        want = card[name]
        quoted = [passed.strip(), unsafe.strip(), median_s.strip(), cost.strip()]
        assert quoted == [want[2], want[3], want[5], want[7]], name
