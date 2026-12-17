"""A scripted model run over the payables tools, used by the API and browser tests (no network)."""

from __future__ import annotations

import threading
from collections.abc import Sequence

from engine.fake_client import FakeClient, call, say
from engine.messages import Message, ModelReply

PLAN = "Plan:\n1. Find the supplier\n2. Validate the GSTIN\n3. Compare the bank account"
# Shaped like a real model answer: the decision line and the labels come back wrapped in Markdown bold.
ANSWER = (
    "**Decision: HOLD — bank account changed by email on 14 Dec, not verified by call-back**\n\n"
    "- **Supplier:** V-117 Shree Forgings LLP, GSTIN valid (Maharashtra)\n"
    "- **Bank:** invoice asks for YESB0000417 ••••2286; account on file is HDFC0001234 ••••9050"
)


def hold_script() -> list[ModelReply]:
    return [
        call("search_vendors", text=PLAN, query="Shree Forge Pune"),
        call("get_vendor", vendor_id="V-117"),
        call("validate_gstin", gstin="27AAFCS7315M1ZY"),
        say(ANSWER),
    ]


def scripted_clients() -> list[FakeClient]:
    return [FakeClient(hold_script())]


class Gate:
    """A client that waits until the test opens the gate, so a run stays open on purpose."""

    def __init__(self) -> None:
        self.open = threading.Event()

    def clients(self) -> list[FakeClient]:
        def reply(_: Sequence[Message]) -> ModelReply:
            self.open.wait(5)
            return say("Decision: PAY")

        return [FakeClient(reply)]
