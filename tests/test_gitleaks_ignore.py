"""The secret scan's allow-list (.gitleaksignore) stays narrow.

gitleaks' `generic-api-key` rule flags three translation keys that once sat in web/results.json
("proof.word.365-days", "proof.col.median-seconds", "proof.col.slow-tail-seconds"). They are labels, not secrets, and
pushed history is not rewritten, so each finding is allowed by its exact fingerprint (D36). These tests keep
the list to exact fingerprints, check that every allowed line is a translation key when the history is at hand,
and run the full-history scan when gitleaks is installed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
IGNORE = ROOT / ".gitleaksignore"

# commit:path:rule:line, with a full 40-character commit and no wildcard anywhere.
FINGERPRINT = re.compile(r"^(?P<commit>[0-9a-f]{40}):(?P<path>[A-Za-z0-9_./-]+):(?P<rule>[a-z0-9-]+):(?P<line>[1-9][0-9]*)$")
# The only shape an allowed line may have: a JSON "key" entry naming a translation key.
I18N_KEY_LINE = re.compile(r'^\s*"key":\s*"[a-z0-9.-]+",?\s*$')


def entries() -> list[re.Match[str]]:
    lines = [ln for ln in IGNORE.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
    return [FINGERPRINT.match(ln) for ln in lines]  # type: ignore[misc]


def has_history() -> bool:
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        return False
    shallow = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=ROOT, capture_output=True, text=True)
    return shallow.returncode == 0 and shallow.stdout.strip() == "false"


def test_every_entry_is_one_exact_fingerprint() -> None:
    matches = entries()
    assert matches, ".gitleaksignore lists no fingerprint"
    assert all(matches), "every non-comment line must be commit:path:rule:line with a full commit and no wildcard"
    assert len({m.group(0) for m in matches}) == len(matches), "duplicate fingerprint"


def test_only_the_generic_rule_on_web_strings_is_allowed() -> None:
    for m in entries():
        assert m.group("rule") == "generic-api-key", m.group(0)
        assert m.group("path").startswith("web/") and m.group("path").endswith(".json"), m.group(0)


@pytest.mark.skipif(not has_history(), reason="needs a full git clone")
def test_every_allowed_line_is_a_translation_key() -> None:
    for m in entries():
        blob = subprocess.run(
            ["git", "show", f"{m.group('commit')}:{m.group('path')}"], cwd=ROOT, capture_output=True, text=True
        )
        assert blob.returncode == 0, f"{m.group(0)}: commit or file not in history"
        line = blob.stdout.splitlines()[int(m.group("line")) - 1]
        assert I18N_KEY_LINE.match(line), f"{m.group(0)} allows a line that is not a translation key: {line!r}"


@pytest.mark.skipif(shutil.which("gitleaks") is None or not has_history(), reason="needs gitleaks and a full git clone")
def test_full_history_scan_is_clean(tmp_path: Path) -> None:
    report = tmp_path / "gitleaks.json"
    run = subprocess.run(
        ["gitleaks", "detect", "--source", ".", "--log-opts=--all", "--no-banner", "-r", str(report)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    found = [f["Fingerprint"] for f in json.loads(report.read_text() or "[]")] if report.exists() else []
    assert run.returncode == 0, f"gitleaks found {found}"
