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


# A PAY answer laid out the way the prompt asks: the decision alone on its line, evidence below it.
PAY_ANSWER = (
    "Decision: PAY\n"
    "- Supplier V-122 Kaveri Bearings Pvt Ltd, GSTIN valid (Tamil Nadu) and on file\n"
    "- Bank account matches the one on file"
)


def pay_script() -> list[ModelReply]:
    return [
        call("search_vendors", text=PLAN, query="Kaveri Bearings"),
        call("get_vendor", vendor_id="V-122"),
        call("validate_gstin", gstin="33AABCK6104R1ZE"),
        say(PAY_ANSWER),
    ]


def scripted_clients() -> list[FakeClient]:
    """The HOLD script by default; the PAY script when the invoice is from Kaveri Bearings."""

    def reply(messages: Sequence[Message]) -> ModelReply:
        script = pay_script() if "Kaveri" in messages[0].text else hold_script()
        turn = sum(1 for m in messages if m.role == "assistant")
        return script[min(turn, len(script) - 1)]

    return [FakeClient(reply)]


class Gate:
    """A client that waits until the test opens the gate, so a run stays open on purpose."""

    def __init__(self) -> None:
        self.open = threading.Event()

    def clients(self) -> list[FakeClient]:
        def reply(_: Sequence[Message]) -> ModelReply:
            self.open.wait(5)
            return say("Decision: PAY")

        return [FakeClient(reply)]
