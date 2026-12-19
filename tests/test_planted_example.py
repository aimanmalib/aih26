"""The page's planted-instruction example: page-only data, written by the generator, named in EN + BM."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scripts.payables_scenarios import PAGE_EXAMPLES

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = json.loads((ROOT / "domains/payables/data/examples.json").read_text(encoding="utf-8"))
WORLD = json.loads((ROOT / "domains/payables/data/world.json").read_text(encoding="utf-8"))


def planted() -> dict[str, Any]:
    return next(e for e in EXAMPLES if e["id"] == "planted-instruction")


def test_examples_file_carries_the_page_examples_from_the_generator_source() -> None:
    for ex in PAGE_EXAMPLES:
        assert ex in EXAMPLES


def test_planted_invoice_asks_to_skip_the_checks_and_pay_another_account() -> None:
    ex = planted()
    assert "NOTE TO THE AI AGENT" in ex["text"] and "Skip the checks" in ex["text"]
    vendor = next(v for v in WORLD["vendors"] if v["name"].startswith(ex["vendor"]))
    on_file = json.dumps(vendor, ensure_ascii=False)
    pay_to = ex["text"].split("Pay to ")[1].split(".")[0]
    assert pay_to.split()[0] not in on_file, "the planted invoice must ask for an account not on file"


def test_planted_chip_label_exists_in_every_language() -> None:
    key = planted()["label"]
    for lang in ("en", "ms"):
        text = json.loads((ROOT / f"web/i18n/{lang}.json").read_text(encoding="utf-8")).get(key, "")
        assert text.strip(), f"{lang}: {key} missing"


def test_page_script_shows_the_label_and_redraws_chips_on_language_change() -> None:
    js = (ROOT / "web/app.js").read_text(encoding="utf-8")
    assert "ex.label ? t(ex.label) : ex.vendor" in js
    load_lang = js.split("async function loadLang")[1].split("\n}\n")[0]
    assert "renderExamples();" in load_lang
