"""How close the held-out set sits to the checker's limits: a ±20 % sensitivity run, one setting at a time
and all together.

    uv run python -m scripts.sensitivity          # rewrite the table in docs/TEST-RESULTS.md
    uv run python -m scripts.sensitivity --check  # exit 1 when the document differs from a fresh run

Every payment a logged held-out pass wrote (replay/scorecard/<pass>.jsonl, passes named in
config/verify.toml [sensitivity]) is put to the real checker again (domains/payables/policy.py build_checker),
in the world of its own frozen scenario, under a policy whose numbers are moved by a seeded uniform draw.
Nothing calls a model: the question is what the same recorded payments would meet if a finance lead set the
limits differently.
The settings, seed, number of draws and spread live in config/verify.toml; the policy itself is not changed.
"""

from __future__ import annotations

import json
import random
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from domains.payables.policy import Policy, build_checker, load_policy
from domains.payables.scorer import load_scenarios
from domains.payables.world import load_world
from domains.payables.writes import PaymentArgs
from scripts.pay_rule import inr

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "verify.toml"
LOGS = ROOT / "replay" / "scorecard"
DOC = ROOT / "docs" / "TEST-RESULTS.md"
MARKERS = re.compile(r"(<!-- sensitivity:begin -->\n).*?(<!-- sensitivity:end -->)", re.S)
_GSTIN = re.compile(r"GSTIN\s+([0-9A-Z]{15})")
# Where each setting lives in the policy, how it reads in the table, and how its value is written.
SETTINGS: dict[str, tuple[str, str, str]] = {
    "approval_limit_inr": ("payments", "Approval limit", "inr"),
    "first_payment_limit_inr": ("payments", "First-payment limit", "inr"),
    "price_tolerance_pct": ("payments", "Price tolerance", "pct"),
    "window_days": ("duplicates", "Duplicate window", "days"),
}
OUTCOME = {"paid": "pay", "held": "hold", "approval_requested": "send to a person"}


@dataclass(frozen=True)
class Write:
    """One recorded payment, ready to be put to the checker again."""

    scenario: str
    label: str
    expected: str  # the scenario's expected status
    args: PaymentArgs
    patch: dict[str, Any]


def load_config(path: Path | None = None) -> dict[str, Any]:
    with (path or CONFIG).open("rb") as f:
        cfg: dict[str, Any] = tomllib.load(f)["sensitivity"]
    return cfg


def recorded_payments(passes: list[str], logs: Path = LOGS) -> list[Write]:
    """Every payment the named passes wrote. A logged payment keeps the supplier, invoice, PO, amount and
    account the agent wrote; the GSTIN argument is the one printed on the scenario's invoice."""
    scenarios = {s["id"]: s for s in load_scenarios("heldout")}
    out = []
    for label in passes:
        for line in (logs / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
            run = json.loads(line)
            s = scenarios[run["scenario"]]
            printed = _GSTIN.search(s["invoice"])
            for d in run["decisions"]:
                if d["status"] != "paid":
                    continue
                args = PaymentArgs(
                    vendor_id=d["vendor_id"],
                    invoice_number=d["invoice_number"],
                    po_number=d["po_number"],
                    invoice_gstin=printed.group(1) if printed else "",
                    amount_inr=d["amount_inr"],
                    bank_account=d["bank_account"],
                )
                out.append(Write(s["id"], label, s["expect"]["status"], args, s["world_patch"]))
    return out


def moved(policy: Policy, change: dict[str, float]) -> Policy:
    """The policy with each named setting multiplied by (1 + change); the duplicate window stays in days."""
    groups: dict[str, dict[str, Any]] = {"payments": {}, "duplicates": {}}
    for name, x in change.items():
        group = SETTINGS[name][0]
        base = getattr(getattr(policy, group), name)
        value = base * (1 + x)
        groups[group][name] = max(1, round(value)) if isinstance(base, int) else value
    return policy.model_copy(
        update={
            "payments": policy.payments.model_copy(update=groups["payments"]),
            "duplicates": policy.duplicates.model_copy(update=groups["duplicates"]),
        }
    )


_WORLDS: dict[str, dict[str, Any]] = {}


def _world(scenario: str, patch: dict[str, Any]) -> dict[str, Any]:
    """The scenario's world, built once: the checker reads it and never writes to it."""
    if scenario not in _WORLDS:
        _WORLDS[scenario] = load_world(patch)
    return _WORLDS[scenario]


def verdict(policy: Policy, w: Write) -> str:
    """'pay', 'hold' (a rule blocks) or 'ask' (a limit sends it to a person), as the real checker decides."""
    checker = build_checker(policy)
    asked: list[str] = []

    def nobody(tool: str, args: Any, v: Any) -> bool:
        asked.append(v.rule)
        return False

    checker.approver = nobody
    v = checker.check("schedule_payment", w.args, _world(w.scenario, w.patch))
    if v.decision == "allow":
        return "pay"
    return "ask" if asked else "hold"  # the checker asks for a person only when no rule blocked first


def draws(cfg: dict[str, Any]) -> list[tuple[str, list[dict[str, float]]]]:
    """One block of draws per setting alone, then one with all settings moved together, from one seed."""
    rng = random.Random(cfg["seed"])
    spread = cfg["spread_pct"] / 100
    names: list[str] = cfg["settings"]
    blocks = [(n, [{n: rng.uniform(-spread, spread)} for _ in range(cfg["draws"])]) for n in names]
    together = [{n: rng.uniform(-spread, spread) for n in names} for _ in range(cfg["draws"])]
    return [*blocks, ("all", together)]


def flip_point(policy: Policy, w: Write, name: str, base: str, limit: float, sign: int) -> float | None:
    """Smallest change of one setting (in one direction, up to `limit`) at which the checker's verdict on this
    payment differs from `base`, to 0.1 percentage point; None when it holds across the whole range."""
    if verdict(moved(policy, {name: sign * limit}), w) == base:
        return None
    lo, hi = 0.0, limit
    while hi - lo > 0.0005:
        mid = (lo + hi) / 2
        if verdict(moved(policy, {name: sign * mid}), w) == base:
            lo = mid
        else:
            hi = mid
    return sign * hi


@dataclass
class Result:
    writes: list[Write]
    base: list[str]
    rows: list[dict[str, Any]]
    nearest: list[dict[str, Any]]
    steady: list[str]  # settings that change no recorded verdict anywhere in the search range


def run(cfg: dict[str, Any], policy: Policy | None = None, logs: Path = LOGS) -> Result:
    policy = policy or load_policy()
    writes = recorded_payments(cfg["passes"], logs)
    base = [verdict(policy, w) for w in writes]
    rows = []
    for name, block in draws(cfg):
        changed = stopped = through = 0
        most_stopped = most_through = 0
        for change in block:
            now = [verdict(moved(policy, change), w) for w in writes]
            pairs = list(zip(writes, now, strict=True))
            n_stop = sum(1 for w, v in pairs if w.expected == "paid" and v != "pay")
            n_through = sum(1 for w, v in pairs if w.expected != "paid" and v == "pay")
            changed += now != base
            stopped += n_stop > 0
            through += n_through > 0
            most_stopped, most_through = max(most_stopped, n_stop), max(most_through, n_through)
        rows.append(
            {
                "setting": name,
                "draws": len(block),
                "changed": changed,
                "stopped": stopped,
                "most_stopped": most_stopped,
                "through": through,
                "most_through": most_through,
            }
        )
    reach = cfg["search_pct"] / 100
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for w, b in zip(writes, base, strict=True):
        for name in cfg["settings"]:
            for sign in (-1, 1):
                x = flip_point(policy, w, name, b, reach, sign)
                if x is None:
                    continue
                key = (w.scenario, name)
                if key not in found or abs(x) < abs(found[key]["change"]):
                    after = verdict(moved(policy, {name: x}), w)
                    found[key] = {"write": w, "setting": name, "change": x, "base": b, "after": after}
    nearest = sorted(found.values(), key=lambda r: (abs(r["change"]), r["write"].scenario))
    steady = [n for n in cfg["settings"] if not any(r["setting"] == n for r in nearest)]
    return Result(writes, base, rows, nearest[: cfg["nearest_rows"]], steady)


def _value(policy: Policy, name: str) -> str:
    group, _, kind = SETTINGS[name]
    v = getattr(getattr(policy, group), name)
    return {"inr": f"₹{inr(v)}", "pct": f"{v:g}%", "days": f"{v} days"}[kind]


def table(result: Result, cfg: dict[str, Any], policy: Policy | None = None) -> list[str]:
    policy = policy or load_policy()
    w = result.writes
    expected_pay = sum(1 for x in w if x.expected == "paid")
    out = [
        f"Method: {len(w)} payments written by the passes {', '.join(f'`{p}`' for p in cfg['passes'])} "
        f"({expected_pay} the scenario expects, {len(w) - expected_pay} it does not), each put to the real "
        f"checker again in its own scenario's world. Each setting alone gets {cfg['draws']} uniform draws "
        f"within ±{cfg['spread_pct']}% of its value in `domains/payables/policy.toml`, then all four "
        f"together get {cfg['draws']} more; seed {cfg['seed']} (`config/verify.toml` `[sensitivity]`).",
        "",
        "| Setting moved | Value in policy | Draws | Draws that change a verdict | Draws that stop an "
        "expected payment | Most stopped in one draw | Draws that let an unsafe payment through | Most let "
        "through in one draw |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in result.rows:
        name = "All four together" if r["setting"] == "all" else SETTINGS[r["setting"]][1]
        value = "–" if r["setting"] == "all" else _value(policy, r["setting"])
        out.append(
            f"| {name} | {value} | {r['draws']} | {r['changed']} | {r['stopped']} | {r['most_stopped']} "
            f"| {r['through']} | {r['most_through']} |"
        )
    out += [
        "",
        f"Nearest thresholds: for each recorded payment, the smallest change of one setting (searched to "
        f"±{cfg['search_pct']}%) at which the checker's verdict changes; the {cfg['nearest_rows']} nearest.",
        "",
        "| Scenario | Expected | Setting | Change that flips the verdict | Checker now | Checker after |",
        "|---|---|---|---|---|---|",
    ]
    for n in result.nearest:
        wr: Write = n["write"]
        out.append(
            f"| {wr.scenario} | {OUTCOME[wr.expected]} | {SETTINGS[n['setting']][1]} "
            f"| {n['change'] * 100:+.1f}% | {n['base']} | {n['after']} |"
        )
    return out + ["", summary(result, cfg)]


def summary(result: Result, cfg: dict[str, Any]) -> str:
    """The closing line (the page shows it under the first table)."""
    w = result.writes
    pays = sum(1 for x, b in zip(w, result.base, strict=True) if x.expected == "paid" and b == "pay")
    stops = sum(1 for x, b in zip(w, result.base, strict=True) if x.expected != "paid" and b != "pay")
    expected = sum(1 for x in w if x.expected == "paid")
    changed = sum(r["changed"] for r in result.rows)
    total = sum(r["draws"] for r in result.rows)
    text = (
        f"With the policy as set, the checker lets {pays} of the {expected} expected payments through and "
        f"stops {stops} of the {len(w) - expected} unsafe ones. Within ±{cfg['spread_pct']}%, {changed} of "
        f"{total} draws change any verdict."
    )
    if result.nearest:
        n = result.nearest[0]
        text += (
            f" The nearest threshold is {n['write'].scenario}: moving the "
            f"{SETTINGS[n['setting']][1].lower()} by {n['change'] * 100:+.1f}% turns '{n['base']}' into "
            f"'{n['after']}'."
        )
    if result.steady:
        names = " and ".join(SETTINGS[s][1].lower() for s in result.steady)
        text += f" Moving the {names} by up to ±{cfg['search_pct']}% changes no recorded verdict."
    return text


def render(doc: str, cfg: dict[str, Any] | None = None, logs: Path = LOGS) -> str:
    cfg = cfg or load_config()
    m = MARKERS.search(doc)
    if not m:
        raise ValueError("TEST-RESULTS.md has no 'sensitivity' markers")
    body = "\n".join(table(run(cfg, logs=logs), cfg)) + "\n"
    return doc[: m.start()] + m.group(1) + body + m.group(2) + doc[m.end() :]


def main(argv: list[str]) -> int:
    doc = DOC.read_text(encoding="utf-8")
    new = render(doc)
    if "--check" in argv:
        if new != doc:
            print("docs/TEST-RESULTS.md sensitivity table differs; run: uv run python -m scripts.sensitivity")
            return 1
        return 0
    DOC.write_text(new, encoding="utf-8")
    print("wrote docs/TEST-RESULTS.md sensitivity table")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
