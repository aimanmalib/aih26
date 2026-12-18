"""The one-command Docker path (compose.yaml) stays honest without running Docker here.

CI builds and runs both services for real (.github/workflows/ci.yml, job "compose"). These tests catch the
cheap ways that path can break between CI runs: the verify image leaving out a folder the replay reads, a
secret reaching the build context, the keyless service gaining network or a key, or the README naming a
command compose.yaml does not define.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "compose.yaml"
VERIFY_DOCKERFILE = ROOT / "deploy" / "verify.Dockerfile"
VERIFY_IGNORE = ROOT / "deploy" / "verify.Dockerfile.dockerignore"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def copied_paths(dockerfile: Path) -> list[str]:
    """Every source path a COPY line takes from the build context (COPY --from=<image> lines take none)."""
    out: list[str] = []
    for line in dockerfile.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if not parts or parts[0] != "COPY" or any(p.startswith("--from=") for p in parts):
            continue
        out += [p.rstrip("/") for p in parts[1:-1] if not p.startswith("--")]
    return out


def service_block(name: str) -> str:
    text = COMPOSE.read_text(encoding="utf-8")
    m = re.search(rf"^  {name}:\n((?:    .*\n|\n)*)", text, re.M)
    assert m, f"compose.yaml has no service {name!r}"
    return m.group(1)


def test_verify_image_holds_everything_the_replay_reads(tmp_path: Path) -> None:
    # Rebuild the image's /app from the COPY lines alone, then run the replay there:
    # a folder left out fails it.
    for rel in copied_paths(VERIFY_DOCKERFILE):
        src = ROOT / rel
        assert src.exists(), f"verify.Dockerfile copies {rel}, which is not in the repository"
        if src.is_dir():
            shutil.copytree(src, tmp_path / rel, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(src, tmp_path / rel)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    run = subprocess.run(
        [sys.executable, "-m", "scripts.verify"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    assert "verify: all checks passed" in run.stdout


def test_build_contexts_keep_secrets_and_state_out() -> None:
    for ignore in (VERIFY_IGNORE, ROOT / "deploy" / "Dockerfile.dockerignore"):
        rules = {r.strip() for r in ignore.read_text(encoding="utf-8").splitlines()}
        for needed in ("**/.env", "**/.env.*", "state/", ".git/"):
            assert needed in rules, f"{ignore.name} does not exclude {needed}"
    assert not {"state", ".env", "dalaman"} & set(copied_paths(VERIFY_DOCKERFILE))


def test_verify_service_runs_without_key_or_network() -> None:
    block = service_block("verify")
    assert "dockerfile: deploy/verify.Dockerfile" in block
    assert "network_mode: none" in block
    assert "env_file" not in block and "environment" not in block


def test_page_service_uses_the_deployed_image_recipe() -> None:
    block = service_block("vouch")
    assert "dockerfile: deploy/Dockerfile" in block
    assert re.search(r"- \"(?:127\.0\.0\.1:)?8080:8080\"", block)
    assert "required: false" in block  # .env is optional: the page opens without a key


def test_readme_and_ci_run_the_compose_commands() -> None:
    for doc in ("README.md", "README.ms.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        assert "docker compose run --rm verify" in text, doc
        assert "docker compose up vouch" in text, doc
    ci = WORKFLOW.read_text(encoding="utf-8")
    assert "docker compose run --rm verify" in ci
    assert "docker compose up" in ci
