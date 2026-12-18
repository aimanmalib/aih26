"""The one-line payment rule quoted in the documents, rendered from domains/payables/policy.toml.

The wording lives in config/verify.toml [pay_rule]; this module only fills in the policy numbers and reports
any document that no longer carries the rendered line. `make verify` runs `problems()`.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from domains.payables.policy import Policy, load_policy

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "verify.toml"


def load_config(path: Path | None = None) -> dict[str, Any]:
    with (path or CONFIG).open("rb") as f:
        cfg: dict[str, Any] = tomllib.load(f)["pay_rule"]
    return cfg


def inr(amount: float) -> str:
    """Indian digit grouping: 500000 -> 5,00,000 (last three digits, then pairs)."""
    digits = str(int(amount))
    head, tail = digits[:-3], digits[-3:]
    while len(head) > 2:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"{head},{tail}" if head else tail


def render(policy: Policy, lang: str = "en", cfg: dict[str, Any] | None = None) -> str:
    cfg = cfg or load_config()
    pay = policy.payments
    template: str = cfg[lang]
    return template.format(
        approval=inr(pay.approval_limit_inr),
        first=inr(pay.first_payment_limit_inr),
        tolerance=f"{pay.price_tolerance_pct:g}",
        days=policy.duplicates.window_days,
    )


def flat(text: str) -> str:
    return " ".join(text.split())


def problems(policy: Policy | None = None, root: Path = ROOT, cfg: dict[str, Any] | None = None) -> list[str]:
    cfg = cfg or load_config()
    policy = policy or load_policy()
    out = []
    for file, lang in cfg["files"]:
        if flat(render(policy, lang, cfg)) not in flat((root / file).read_text(encoding="utf-8")):
            out.append(f"{file}: the '{cfg[lang][:12]}…' line differs from domains/payables/policy.toml")
    return out


def strip(text: str, policy: Policy | None = None, cfg: dict[str, Any] | None = None) -> str:
    """Text without the rendered rule, so its policy numbers are not read as test figures."""
    cfg = cfg or load_config()
    policy = policy or load_policy()
    text = flat(text)
    for lang in ("en", "ms"):
        text = text.replace(flat(render(policy, lang, cfg)), " ")
    return text
