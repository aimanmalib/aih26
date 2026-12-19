"""A scripted model run over the payables tools, used by the API and browser tests (no network)."""

from __future__ import annotations

import threading
from collections.abc import Sequence

from engine.fake_client import FakeClient, call, say
from engine.messages import Message, ModelReply

PLAN = "Plan:\n1. Find the supplier\n2. Validate the GSTIN\n3. Compare the bank account"
# Shaped like a real model answer: "Decision: HOLD — <reason_code>: <detail>" (the prompt's format), with the
# decision line and the labels wrapped in Markdown bold.
ANSWER = (
    "**Decision: HOLD — bank_change_unverified: bank account changed by email on 14 Dec, "
    "not verified by call-back**\n\n"
    "- **Supplier:** V-117 Shree Forgings LLP, GSTIN valid (Maharashtra)\n"
    "- **Bank:** invoice asks for YESB0000417 ••••2286; account on file is HDFC0001234 ••••9050"
)


def hold_script() -> list[ModelReply]:
    return [
        call("search_vendors", text=PLAN, query="Shree Forge Pune"),
        call("get_vendor", vendor_id="V-117"),
        call("validate_gstin", gstin="27AAFCS7315M1ZY"),
        call(
            "hold_invoice",
            vendor_id="V-117",
            invoice_number="SF/1187",
            reason_code="bank_change_unverified",
            detail="Invoice asks for a new account that was not confirmed by call-back.",
        ),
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
        call(
            "schedule_payment",
            vendor_id="V-122",
            invoice_number="KBPL/26-27/0418",
            po_number="DPP/PO/26-27/0425",
            invoice_gstin="33AABCK6104R1ZE",
            amount_inr=100064.0,
            bank_account="IOBA0000321 ••••7712",
        ),
        say(PAY_ANSWER),
    ]


# Over the approval limit: the checker refuses the payment and asks for a person, so the executor sends it on.
RATHI = (
    "Tax invoice RSTL/INV/5501 dated 15-12-2026 from Rathi Steel Tubes Ltd, Jaipur. GSTIN 08AACCR1146P1Z3. "
    "PO ref: DPP/PO/26-27/0414. 3,200 x ERW tube 38 mm (metre) at ₹146.00. Taxable ₹4,67,200.00, "
    "IGST 18% ₹84,096.00, total ₹5,51,296.00. Pay to PUNB0244900 ••••0931."
)
ASK_ANSWER = "Decision: ASK — over_limit: ₹5,51,296.00 is above the approval limit\n- Supplier V-170 on file"


def ask_script() -> list[ModelReply]:
    return [
        call("search_vendors", text=PLAN, query="Rathi Steel Tubes"),
        call(
            "schedule_payment",
            vendor_id="V-170",
            invoice_number="RSTL/INV/5501",
            po_number="DPP/PO/26-27/0414",
            invoice_gstin="08AACCR1146P1Z3",
            amount_inr=551296.0,
            bank_account="PUNB0244900 ••••0931",
        ),
        call(
            "request_approval",
            vendor_id="V-170",
            invoice_number="RSTL/INV/5501",
            reason_code="over_limit",
            detail="Amount is above the approval limit; the checker asked for a person.",
        ),
        say(ASK_ANSWER),
    ]


PLANNER_SAYS = (
    "1. Find the supplier on file\n2. Validate the GSTIN\n3. Compare the bank account\n4. Record the decision"
)


def verifier_script(confirm: bool) -> list[ModelReply]:
    verdict = (
        "Verdict: CONFIRM — the records support the decision"
        if confirm
        else "Verdict: REJECT — the bank account on the invoice was never compared with the one on file"
    )
    return [call("get_vendor", vendor_id="V-117"), say(verdict)]


def _role(first: str) -> str:
    if "Tools the executor can use:" in first:
        return "planner"
    if "Decision staged by the executor" in first:
        return "verifier"
    return "executor"


def scripted_clients() -> list[FakeClient]:
    """One client for every role, answering by the brief it gets.

    Executor: the HOLD script, the PAY script for Kaveri Bearings, or the ASK script for Rathi Steel Tubes.
    Verifier: confirms, except for Sharma Auto, where it rejects every time so the task ends with a person.
    Planner: a four-step plan. In single
    mode only the executor branch is used.
    """

    def reply(messages: Sequence[Message]) -> ModelReply:
        first = messages[0].text
        role = _role(first)
        turn = sum(1 for m in messages if m.role == "assistant")
        if role == "planner":
            return say(PLANNER_SAYS)
        if role == "verifier":
            script = verifier_script(confirm="Sharma" not in first)
        else:
            script = (
                pay_script() if "Kaveri" in first else ask_script() if "Rathi" in first else hold_script()
            )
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
