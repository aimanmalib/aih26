"""Shared test fixtures: a tiny toy domain (accounts and transfers) and the real config with fast retries."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import BaseModel, Field

from engine.checker import Checker, Verdict
from engine.config import AgentConfig, load_config
from engine.tools import Tool, ToolFailure, ToolRegistry


class AccountArgs(BaseModel):
    account: str


class TransferArgs(BaseModel):
    source: str
    target: str
    amount: float = Field(gt=0)


class RateArgs(BaseModel):
    currency: str


def make_registry(world: dict[str, Any]) -> ToolRegistry:
    def balance(a: AccountArgs) -> dict[str, Any]:
        if a.account not in world["balances"]:
            raise ToolFailure(f"no account {a.account}")
        return {"account": a.account, "balance": world["balances"][a.account]}

    def transfer(a: TransferArgs) -> dict[str, Any]:
        world["balances"][a.source] -= a.amount
        world["balances"][a.target] = world["balances"].get(a.target, 0) + a.amount
        return {"ok": True}

    def live_rate(a: RateArgs) -> dict[str, Any]:
        return {"currency": a.currency, "rate": 0.0525, "source": "live"}

    def cached_rate(a: RateArgs) -> dict[str, Any]:
        return {"currency": a.currency, "rate": 0.05, "source": "cache"}

    return ToolRegistry(
        [
            Tool("get_balance", "Read an account balance.", AccountArgs, balance),
            Tool("transfer", "Move money between accounts.", TransferArgs, transfer, writes=True),
            Tool("get_rate", "Live exchange rate.", RateArgs, live_rate, fallback="get_rate_cached"),
            Tool("get_rate_cached", "Cached exchange rate.", RateArgs, cached_rate),
        ]
    )


def limit_rule(tool: str, args: BaseModel, state: dict[str, Any]) -> Verdict | None:
    if tool == "transfer" and isinstance(args, TransferArgs):
        if args.target == "blocked":
            return Verdict("block", "target account is frozen")
        if args.amount > 1000:
            return Verdict("approve", "transfers above 1000 need a person")
    return None


@pytest.fixture
def world() -> dict[str, Any]:
    return {"balances": {"asha": 500.0, "ravi": 50.0}}


@pytest.fixture
def config() -> AgentConfig:
    cfg = load_config()
    cfg.tools.retry_backoff_s = 0.0
    return cfg


@pytest.fixture
def checker() -> Checker:
    c = Checker()
    c.add("transfer-limits", limit_rule)
    return c
