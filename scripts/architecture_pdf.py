"""Export docs/ARCHITECTURE.md to PDF, with its Mermaid diagrams drawn.

Usage: uv run python -m scripts.architecture_pdf

The Markdown is rendered in Chromium by marked and the diagrams by Mermaid (pinned versions in
config/docs.toml), with the page's own colours and fonts. Relative links become GitHub links so they
still open from a downloaded PDF.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent

STYLE = """
@page { margin: 16mm 14mm; }
:root { color-scheme: light; } html { background: var(--paper); }
body { font: 10.5pt/1.5 var(--display); color: var(--ink); background: var(--paper);
  max-width: 180mm; }
h1 { font-size: 26pt; margin: 0 0 6pt; } h2 { font-size: 15pt; margin: 18pt 0 6pt; break-after: avoid; }
code, pre { font-family: var(--mono); font-size: 8.5pt; }
table { border-collapse: collapse; width: 100%; font-size: 9pt; break-inside: avoid; }
th, td { border: 1px solid var(--rule); padding: 3pt 5pt; text-align: left; vertical-align: top; }
a { color: var(--signal-ink); } .mermaid { break-inside: avoid; text-align: center; margin: 8pt 0; }
.mermaid svg { max-width: 100%; max-height: 235mm; height: auto; }
"""


def page_tokens() -> str:
    """The light-scheme colour and font tokens of the page (the first :root block of web/style.css)."""
    css = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
    start = css.index(":root")
    return css[start : css.index("}", start) + 1]


def mermaid_init(tokens_css: str) -> dict[str, Any]:
    """Mermaid's theme from the same tokens: white boxes, ink lines and text, the page's font."""
    tok = dict(re.findall(r"(--[\w-]+):\s*([^;]+);", tokens_css))
    return {
        "startOnLoad": False,
        "theme": "base",
        "themeVariables": {
            "primaryColor": tok["--surface"],
            "primaryBorderColor": tok["--ink"],
            "primaryTextColor": tok["--ink"],
            "lineColor": tok["--ink-2"],
            "fontFamily": tok["--display"].strip().replace('"', ""),
        },
    }


def load_config() -> dict[str, Any]:
    with (ROOT / "config" / "docs.toml").open("rb") as f:
        cfg: dict[str, Any] = tomllib.load(f)["architecture_pdf"]
    return cfg


def _js(value: str) -> str:
    """A JavaScript string literal that is safe inside a <script> element."""
    return json.dumps(value).replace("</", "<\\/")


def page_html(markdown: str, cfg: dict[str, Any]) -> str:
    """A self-rendering page: marked turns the Markdown into HTML, Mermaid draws the diagrams."""
    tokens = page_tokens()
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<link href="{cfg["fonts_css"]}" rel="stylesheet">
<style>{tokens}{STYLE}</style>
<script src="{cfg["marked_js"]}"></script><script src="{cfg["mermaid_js"]}"></script></head>
<body><main id="doc"></main><script>
const md = {_js(markdown)};
const base = {_js(cfg["repo_blob_base"])};
const renderer = new marked.Renderer();
const code = renderer.code.bind(renderer);
renderer.code = (tok) => tok.lang === "mermaid"
  ? '<pre class="mermaid">' + tok.text.replace(/</g, "&lt;") + "</pre>" : code(tok);
document.getElementById("doc").innerHTML = marked.parse(md, {{renderer}});
for (const a of document.querySelectorAll("a[href]")) {{
  const h = a.getAttribute("href");
  if (!/^(https?:|#|mailto:)/.test(h)) a.href = new URL(h, base).href;
}}
mermaid.initialize({json.dumps(mermaid_init(tokens))});
document.fonts.ready.then(() => mermaid.run()).then(() => document.body.dataset.ready = "1",
  (e) => console.error("mermaid: " + (e && (e.message || e.str || JSON.stringify(e)))));
</script></body></html>"""


def main() -> None:
    cfg = load_config()
    markdown = (ROOT / cfg["source"]).read_text(encoding="utf-8")
    html = page_html(markdown, cfg)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context().new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.set_content(html, wait_until="networkidle")
        try:
            page.wait_for_selector("body[data-ready='1']", state="attached", timeout=60_000)
        except Exception:
            raise SystemExit("page did not finish rendering: " + "; ".join(errors)) from None
        page.emulate_media(media="print")
        page.pdf(path=str(ROOT / cfg["output"]), format=cfg["page_format"], print_background=True)
        browser.close()
    print(f"pdf: {cfg['output']}")


if __name__ == "__main__":
    main()
