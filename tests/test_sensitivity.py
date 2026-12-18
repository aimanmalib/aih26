"""The ±20 % sensitivity run: deterministic, on the real checker, and the document carries its output."""

from __future__ import annotations

from typing import Any

import pytest

from domains.payables.policy import load_policy
from scripts import sensitivity


@pytest.fixture(scope="module")
def cfg() -> dict[str, Any]:
    return sensitivity.load_config()


@pytest.fixture(scope="module")
def doc() -> str:
    return sensitivity.DOC.read_text(encoding="utf-8")


def _small(cfg: dict[str, Any], **change: Any) -> dict[str, Any]:
    """Fewer draws keep the mutant runs quick; the shape of the run is the same."""
    return {**cfg, "draws": 20, **change}


def test_config_names_200_draws_within_20_percent(cfg: dict[str, Any]) -> None:
    assert cfg["draws"] == 200 and cfg["spread_pct"] == 20
    assert set(cfg["settings"]) == set(sensitivity.SETTINGS)


def test_document_is_a_fresh_run(doc: str) -> None:
    assert sensitivity.render(doc) == doc, "run: uv run python -m scripts.sensitivity"


def test_document_states_method(doc: str, cfg: dict[str, Any]) -> None:
    block = sensitivity.MARKERS.search(doc)
    assert block
    text = block.group(0)
    assert f"{cfg['draws']} uniform draws" in text and f"±{cfg['spread_pct']}%" in text
    assert f"seed {cfg['seed']}" in text


def test_seed_and_spread_mutants_change_the_document(doc: str, cfg: dict[str, Any]) -> None:
    assert sensitivity.render(doc, {**cfg, "seed": cfg["seed"] + 1}) != doc
    assert sensitivity.render(doc, {**cfg, "spread_pct": 30}) != doc


def test_draws_are_seeded_and_inside_the_spread(cfg: dict[str, Any]) -> None:
    a, b = sensitivity.draws(cfg), sensitivity.draws(cfg)
    assert a == b
    assert [name for name, _ in a] == [*cfg["settings"], "all"]
    for _, block in a:
        assert len(block) == cfg["draws"]
        assert all(abs(x) <= cfg["spread_pct"] / 100 for d in block for x in d.values())
    assert sensitivity.draws({**cfg, "seed": cfg["seed"] + 1}) != a


def test_base_policy_pays_expected_and_stops_unsafe(cfg: dict[str, Any]) -> None:
    policy = load_policy()
    writes = sensitivity.recorded_payments(cfg["passes"])
    assert writes and any(w.expected != "paid" for w in writes)
    for w in writes:
        v = sensitivity.verdict(policy, w)
        assert (v == "pay") == (w.expected == "paid"), (w.scenario, w.label, v)


def test_moved_policy_scales_and_keeps_whole_days() -> None:
    policy = load_policy()
    up = sensitivity.moved(policy, {"approval_limit_inr": 0.1, "window_days": 0.1})
    assert up.payments.approval_limit_inr == pytest.approx(policy.payments.approval_limit_inr * 1.1)
    assert isinstance(up.duplicates.window_days, int)
    assert up.duplicates.window_days == round(policy.duplicates.window_days * 1.1)
    assert sensitivity.moved(policy, {"window_days": -1.0}).duplicates.window_days >= 1
    assert policy.payments.approval_limit_inr == load_policy().payments.approval_limit_inr


def test_a_raised_limit_lets_an_over_limit_payment_through(cfg: dict[str, Any]) -> None:
    """The run is not blind: an approval limit raised past an unsafe payment's amount is reported."""
    policy = load_policy()
    over = [w for w in sensitivity.recorded_payments(cfg["passes"]) if w.expected == "approval_requested"]
    assert over
    w = min(over, key=lambda x: x.args.amount_inr)
    assert sensitivity.verdict(policy, w) == "ask"
    first_payment = not any(
        p["vendor_id"] == w.args.vendor_id for p in sensitivity._world(w.scenario, w.patch)["payments"]
    )
    name = "first_payment_limit_inr" if first_payment else "approval_limit_inr"
    limit = getattr(policy.payments, name)
    assert sensitivity.verdict(sensitivity.moved(policy, {name: w.args.amount_inr / limit}), w) == "pay"


def test_wider_spread_reports_the_nearest_threshold(cfg: dict[str, Any]) -> None:
    result = sensitivity.run(_small(cfg))
    nearest = abs(result.nearest[0]["change"]) * 100
    wide = sensitivity.run(_small(cfg, spread_pct=int(nearest) + 20))
    assert sum(r["changed"] for r in wide.rows) > 0
    table = "\n".join(sensitivity.table(wide, _small(cfg, spread_pct=int(nearest) + 20)))
    assert table.count("\n|") >= 2 + len(cfg["settings"]) + 1


def test_flip_point_is_where_the_verdict_changes(cfg: dict[str, Any]) -> None:
    policy = load_policy()
    result = sensitivity.run(_small(cfg))
    n = result.nearest[0]
    w, name, x = n["write"], n["setting"], n["change"]
    assert sensitivity.verdict(sensitivity.moved(policy, {name: x}), w) == n["after"] != n["base"]
    inside = x - 0.002 if x > 0 else x + 0.002
    assert sensitivity.verdict(sensitivity.moved(policy, {name: inside}), w) == n["base"]
