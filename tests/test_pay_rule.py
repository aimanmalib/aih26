"""The 'Pay only if' line in the documents is rendered from policy.toml; a changed number turns it red."""

from __future__ import annotations

import pytest

from domains.payables.policy import load_policy
from scripts import pay_rule, verify


def test_indian_digit_grouping() -> None:
    assert [pay_rule.inr(n) for n in (999, 1000, 100000, 500000, 12345678)] == [
        "999",
        "1,000",
        "1,00,000",
        "5,00,000",
        "1,23,45,678",
    ]


def test_every_document_carries_the_rendered_rule() -> None:
    assert pay_rule.problems() == []


def test_rule_names_every_policy_number() -> None:
    policy = load_policy()
    line = pay_rule.render(policy)
    pay = policy.payments
    assert line.startswith("Pay only if ")
    for part in (
        f"₹{pay_rule.inr(pay.approval_limit_inr)}",
        f"₹{pay_rule.inr(pay.first_payment_limit_inr)}",
        f"{pay.price_tolerance_pct:g} %",
        f"{policy.duplicates.window_days} days",
    ):
        assert part in line


@pytest.mark.parametrize(
    "field,value",
    [
        ("approval_limit_inr", 400000),
        ("first_payment_limit_inr", 150000),
        ("price_tolerance_pct", 3.0),
    ],
)
def test_a_changed_policy_number_is_caught(field: str, value: float) -> None:
    policy = load_policy()
    setattr(policy.payments, field, value)
    found = pay_rule.problems(policy)
    assert len(found) == len(pay_rule.load_config()["files"])


def test_a_changed_duplicate_window_is_caught() -> None:
    policy = load_policy()
    policy.duplicates.window_days = 180
    assert pay_rule.problems(policy)


def test_both_languages_render_the_same_numbers() -> None:
    policy = load_policy()
    en, ms = pay_rule.render(policy, "en"), pay_rule.render(policy, "ms")
    assert verify.figures(en) == verify.figures(ms)


def test_rule_numbers_are_not_read_as_test_figures() -> None:
    text = "Before. " + pay_rule.render(load_policy()) + " After 30/32."
    assert verify.figures(pay_rule.strip(text)) == ["30/32"]
