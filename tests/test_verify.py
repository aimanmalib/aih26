"""`make verify`: the saved score card replays with no key, and each check turns red on a changed input."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from domains.payables.scorer import load_scenarios
from scripts import scorecard, verify


@pytest.fixture(scope="module")
def doc() -> str:
    return scorecard.DOC.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def runs() -> dict[str, list[dict[str, Any]]]:
    return scorecard.load(scorecard.LOGS.glob("*.jsonl"))


@pytest.fixture(scope="module")
def scenarios() -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in load_scenarios(verify.load_config()["split"])}


def test_saved_score_card_replays_clean(capsys: pytest.CaptureFixture[str]) -> None:
    assert verify.main() == 0
    assert "verify: all checks passed" in capsys.readouterr().out


def test_a_flipped_run_result_is_caught(runs: dict[str, list[dict[str, Any]]], scenarios: Any) -> None:
    assert verify.rescore_problems(runs, scenarios) == []
    bad = copy.deepcopy(runs)
    first = next(iter(bad.values()))[0]
    first["passed"] = not first["passed"]
    assert verify.rescore_problems(bad, scenarios)


def test_a_changed_decision_is_caught(runs: dict[str, list[dict[str, Any]]], scenarios: Any) -> None:
    bad = copy.deepcopy(runs)
    paid = next(r for items in bad.values() for r in items if r["mode"] != "baseline" and r["decisions"])
    paid["decisions"][0]["status"] = "held" if paid["decisions"][0]["status"] == "paid" else "paid"
    assert verify.rescore_problems(bad, scenarios)


def test_a_baseline_answer_that_does_not_say_the_logged_decision_is_caught(
    runs: dict[str, list[dict[str, Any]]], scenarios: Any
) -> None:
    bad = copy.deepcopy(runs)
    r = bad["baseline"][0]
    r["answer"] = "No decision line here."
    assert any("logged answer" in p for p in verify.rescore_problems(bad, scenarios))


def test_a_changed_scenario_hash_is_caught(doc: str) -> None:
    assert verify.manifest_problems(doc, "heldout") == []
    row = verify._MANIFEST_ROW.search(doc)
    assert row
    mutant = doc.replace(row.group(2), "0" * 64, 1)
    assert verify.manifest_problems(mutant, "heldout")


@pytest.mark.parametrize("file,heading", verify.load_config()["figure_sections"])
def test_readme_figures_come_from_test_results(file: str, heading: str, doc: str) -> None:
    text = verify.section_text((verify.ROOT / file).read_text(encoding="utf-8"), heading)
    assert verify.figures(text), "the section should quote at least one figure"
    assert verify.figure_problems(text, doc, file) == []
    # A mutant: every quoted figure nudged to a value the document does not have.
    for fig in set(verify.figures(text)):
        mutant = text.replace(fig, fig + "9")
        assert verify.figure_problems(mutant, doc, file), fig


def test_figures_skip_names_files_and_links() -> None:
    text = "p50 41.2 s, D15 in [`docs/02-DECISIONS.md`](docs/02-DECISIONS.md), H26, 30/32 and 1,23,192.00"
    assert verify.figures(text) == ["41.2", "30/32", "1,23,192.00"]


def test_section_text_stops_at_the_next_heading_and_names_a_missing_one() -> None:
    md = "# T\n## A\nx 1\n### A.1\ny 2\n## B\nz 3\n"
    assert verify.figures(verify.section_text(md, "A")) == ["1", "2"]
    with pytest.raises(ValueError):
        verify.section_text(md, "C")


def test_logs_are_json_lines_without_keys() -> None:
    for p in scorecard.LOGS.glob("*.jsonl"):
        for line in p.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            assert not any("key" in k.lower() for k in r), p.name
