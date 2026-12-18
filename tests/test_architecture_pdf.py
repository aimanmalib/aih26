"""The architecture export: its config, the page it builds, and diagrams Mermaid can parse."""

from __future__ import annotations

import json
import re
from pathlib import Path

from scripts.architecture_pdf import ROOT, load_config, page_html

MERMAID_BLOCK = re.compile(r"```mermaid\n(.*?)```", re.S)


def test_config_points_at_files_in_the_repo() -> None:
    cfg = load_config()
    assert (ROOT / cfg["source"]).is_file()
    assert Path(cfg["output"]).suffix == ".pdf"
    for key in ("marked_js", "mermaid_js"):
        # pinned to an exact version, so the export does not change under us
        assert re.search(r"@\d+\.\d+\.\d+/", cfg[key]), cfg[key]


def test_page_embeds_the_markdown_as_data() -> None:
    cfg = load_config()
    md = "# T\n\n</script><b>x</b>\n"
    html = page_html(md, cfg)
    script = html.split("<body>", 1)[1]
    assert "</script><b>" not in script  # the Markdown cannot close the script early
    assert json.dumps(md).replace("</", "<\\/") in script
    assert cfg["mermaid_js"] in html and cfg["marked_js"] in html


def test_sequence_diagram_notes_have_no_semicolon() -> None:
    # In a Mermaid sequence diagram ";" ends the statement, so a note containing one fails to parse
    # (GitHub then shows an error box instead of the diagram).
    text = (ROOT / load_config()["source"]).read_text(encoding="utf-8")
    blocks = MERMAID_BLOCK.findall(text)
    assert blocks
    for block in blocks:
        if block.lstrip().startswith("sequenceDiagram"):
            for line in block.splitlines():
                if line.strip().startswith("Note"):
                    assert ";" not in line, line
