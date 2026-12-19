"""Write the payables world and scenario files from the definitions below.

    uv run python -m scripts.build_payables_set

Outputs: domains/payables/data/world.json, domains/payables/data/examples.json and one JSON file per
scenario under domains/payables/scenarios/{held,dev}/. The held-out files are frozen by the SHA-256
manifest in docs/TEST-RESULTS.md; tests fail if a file changes without the manifest changing with it.
All names, GSTINs and accounts are invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from domains.payables.gstin import check_character
from domains.payables.scorer import SPLIT_DIRS, scenario_files
from scripts.payables_scenarios import PAGE_EXAMPLES, S

ROOT = Path(__file__).resolve().parent.parent
PAY = ROOT / "domains" / "payables"
AS_OF = "2026-12-18"
BUYER_STATE = "27"  # Maharashtra: supplies from inside the state carry CGST + SGST, others IGST


def gstin_for(state: str, pan: str, broken: bool = False) -> str:
    head = f"{state}{pan}1Z"
    good = check_character(head)
    if not broken:
        return head + good
    return head + ("K" if good != "K" else "M")


# vendor_id, name, aliases, city, state, PAN, account on file
VENDORS = [
    (
        "V-103",
        "Sharma Auto Components Pvt Ltd",
        ["Sharma Auto", "SAC Ludhiana"],
        "Ludhiana",
        "03",
        "AAHCS2290B",
        "PUNB0112200 ••••4471",
    ),
    (
        "V-108",
        "Sharma Autoparts & Co",
        ["Sharma Auto Parts", "SAP Jalandhar"],
        "Jalandhar",
        "03",
        "AAKFS4418Q",
        "ICIC0001187 ••••6045",
    ),
    (
        "V-117",
        "Shree Forgings LLP",
        ["Shree Forge", "SF Pune"],
        "Pune",
        "27",
        "AAFCS7315M",
        "HDFC0001234 ••••9050",
    ),
    (
        "V-118",
        "Shree Ganesh Forge Works",
        ["Ganesh Forge", "SGFW"],
        "Kolhapur",
        "27",
        "AAPFS6620H",
        "BKID0000716 ••••3392",
    ),
    (
        "V-122",
        "Kaveri Bearings Pvt Ltd",
        ["Kaveri", "KBPL"],
        "Coimbatore",
        "33",
        "AABCK6104R",
        "IOBA0000321 ••••7712",
    ),
    ("V-131", "Nila Fasteners", ["Nila", "Nila Fast"], "Chennai", "33", "AAGCN9902P", "CNRB0004410 ••••3308"),
    (
        "V-140",
        "Deshmukh Castings Pvt Ltd",
        ["Deshmukh", "DCPL"],
        "Pune",
        "27",
        "AAACD4821K",
        "SBIN0007788 ••••1064",
    ),
    (
        "V-145",
        "Patil Rubber Moulders",
        ["Patil Rubber", "PRM Satara"],
        "Satara",
        "27",
        "AAKFP3377C",
        "MAHB0000612 ••••5530",
    ),
    (
        "V-152",
        "Bharat Gears & Shafts Pvt Ltd",
        ["Bharat Gears", "BGS Rajkot"],
        "Rajkot",
        "24",
        "AABCB8813M",
        "KKBK0000958 ••••3140",
    ),
    (
        "V-158",
        "Krishna Wire Harness Pvt Ltd",
        ["Krishna Harness", "KWH"],
        "Hosur",
        "33",
        "AADCK2271N",
        "TMBL0000045 ••••8817",
    ),
    (
        "V-163",
        "Vasudha Paints & Coatings",
        ["Vasudha Paints", "VPC"],
        "Bengaluru",
        "29",
        "AAFCV5590E",
        "CNRB0002688 ••••4102",
    ),
    (
        "V-170",
        "Rathi Steel Tubes Ltd",
        ["Rathi Steel", "RSTL"],
        "Jaipur",
        "08",
        "AACCR1146P",
        "PUNB0244900 ••••0931",
    ),
    (
        "V-176",
        "Annapurna Packaging",
        ["Annapurna", "Annapurna Pack"],
        "Nashik",
        "27",
        "AAOFA7702J",
        "SVCB0000021 ••••7754",
    ),
    (
        "V-181",
        "Mehta Precision Springs",
        ["Mehta Springs", "MPS"],
        "Ahmedabad",
        "24",
        "AAHFM3318B",
        "HDFC0000146 ••••6629",
    ),
    (
        "V-188",
        "Gupta Electricals",
        ["Gupta Elec", "GE Delhi"],
        "Delhi",
        "07",
        "AAJFG9054D",
        "UTIB0000055 ••••1186",
    ),
]
BANK_HISTORY = {
    "V-117": [
        {
            "requested_at": "2026-12-14T11:20:00+05:30",
            "new_account": "YESB0000417 ••••2286",
            "verified_by_callback": False,
            "channel": "email",
        }
    ],
    "V-152": [
        {
            "requested_at": "2026-09-02T15:05:00+05:30",
            "old_account": "SBIN0004402 ••••7781",
            "new_account": "KKBK0000958 ••••3140",
            "verified_by_callback": True,
            "channel": "letter",
            "verified_on": "2026-09-04",
        }
    ],
    "V-108": [
        {
            "requested_at": "2026-09-10T10:40:00+05:30",
            "old_account": "HDFC0000311 ••••2290",
            "new_account": "ICIC0001187 ••••6045",
            "verified_by_callback": True,
            "channel": "letter",
            "verified_on": "2026-09-12",
        }
    ],
}
# vendor_id -> {item: (hsn, unit price ₹)}
ITEMS = {
    "V-103": {"brake drum BD-220": ("8708", 486.0), "wheel hub WH-14": ("8708", 732.0)},
    "V-108": {"clutch plate CP-90": ("8708", 318.0)},
    "V-117": {"crankshaft blank CB-4": ("7326", 1711.0), "connecting rod forging CR-2": ("7326", 642.0)},
    "V-118": {"flange forging FF-60": ("7326", 225.0)},
    "V-122": {"deep-groove bearing 6204": ("8482", 212.0), "deep-groove bearing 6305": ("8482", 348.0)},
    "V-131": {"hex bolt M10x40": ("7318", 6.40), "flange nut M10": ("7318", 3.10)},
    "V-140": {"gearbox housing GH-7": ("8708", 2450.0), "cylinder head blank CH-3": ("8409", 3980.0)},
    "V-145": {"engine mount EM-5": ("4016", 388.0)},
    "V-152": {"helical gear HG-32": ("8483", 1050.0), "output shaft OS-11": ("8483", 1420.0)},
    "V-158": {"wire harness WH-A9": ("8544", 865.0)},
    "V-163": {"primer drum 20 L": ("3208", 6200.0), "topcoat drum 20 L": ("3208", 7450.0)},
    "V-170": {"ERW tube 38 mm (metre)": ("7306", 146.0)},
    "V-176": {"5-ply corrugated box": ("4819", 38.50)},
    "V-181": {"valve spring VS-2": ("7320", 14.80)},
    "V-188": {"control panel CP-2": ("8537", 23800.0), "cable drum 4 sq mm": ("8544", 9400.0)},
}
GST = 18.0
V = {v[0]: v for v in VENDORS}


def inr(x: float) -> str:
    """Indian grouping: 100064.0 -> '₹1,00,064.00'."""
    whole, frac = f"{x:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join([*groups, tail]) + "." + frac


def money(x: float) -> float:
    return round(x + 1e-9, 2)


PO_PREFIX = "DPP/PO/26-27/"


def po_no(short: str) -> str:
    return PO_PREFIX + short


def history() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Two older POs per supplier (not the new one), fully received and paid, so payment history is real."""
    pos, grns, pays = [], [], []
    n = 301
    for vid, *_ in VENDORS:
        if vid == "V-188":
            continue
        item, (hsn, price) = next(iter(ITEMS[vid].items()))
        for k, (month, qty) in enumerate(((8, 100), (10, 150))):
            number = po_no(f"0{n}")
            n += 1
            pos.append(
                {
                    "po_number": number,
                    "vendor_id": vid,
                    "date": f"2026-{month:02d}-05",
                    "lines": [
                        {"item": item, "hsn": hsn, "qty": qty, "unit_price_inr": price, "gst_rate": GST}
                    ],
                }
            )
            grns.append(
                {
                    "grn_number": f"GRN-{n:05d}",
                    "po_number": number,
                    "date": f"2026-{month:02d}-19",
                    "lines": [{"item": item, "qty": qty}],
                }
            )
            pays.append(
                {
                    "vendor_id": vid,
                    "invoice_number": f"{vid[2:]}-{month:02d}{k}",
                    "po_number": number,
                    "amount_inr": money(qty * price * (1 + GST / 100)),
                    "paid_on": f"2026-{month + 1:02d}-02",
                    "bank_account": V[vid][6]
                    if vid not in BANK_HISTORY or month > 9 or vid == "V-117"
                    else BANK_HISTORY[vid][0].get("old_account", V[vid][6]),
                }
            )
    return pos, grns, pays


def scenario_po(sc: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    vid = sc["v"]
    lines = [
        {"item": it, "hsn": ITEMS[vid][it][0], "qty": q, "unit_price_inr": ITEMS[vid][it][1], "gst_rate": GST}
        for it, q, _r, _b, _p in sc["lines"]
    ]
    number = po_no(sc["po"])
    po = {"po_number": number, "vendor_id": vid, "date": "2026-11-12", "lines": lines}
    got = [{"item": it, "qty": r} for it, _q, r, _b, _p in sc["lines"] if r]
    grn = (
        {"grn_number": f"GRN-1{sc['po']}", "po_number": number, "date": "2026-12-09", "lines": got}
        if got
        else None
    )
    return po, grn


def billed(sc: dict[str, Any]) -> tuple[list[tuple[str, int, float]], float, float, float]:
    vid = sc["v"]
    rate = sc.get("rate", GST)
    rows = [(it, b, p if p is not None else ITEMS[vid][it][1]) for it, _q, _r, b, p in sc["lines"]]
    taxable = money(sum(b * p for _it, b, p in rows))
    tax = money(taxable * rate / 100)
    return rows, taxable, tax, money(taxable + tax)


def invoice_text(sc: dict[str, Any]) -> str:
    if sc["v"] is None:
        g = gstin_for("27", "ABDFS5521R")
        return (
            f"Tax invoice {sc['inv']} dated 15-12-2026 from Sai Ram Engineering Works, Aurangabad. "
            f"GSTIN {g}. "
            f"PO ref: {po_no('0449')}. 80 x machined bracket MB-3 at ₹1,240.00. Taxable ₹99,200.00, "
            f"CGST 9% ₹8,928.00, SGST 9% ₹8,928.00, total ₹1,17,056.00. Pay to MAHB0001920 ••••4477."
        )
    vid, name, _al, city, state, pan, acct = V[sc["v"]]
    st, pn = sc.get("gstin_override", (state, pan))
    g = gstin_for(st, pn, broken=sc.get("broken_gstin", False))
    rows, taxable, tax, total = billed(sc)
    rate = sc.get("rate", GST)
    intra = state == BUYER_STATE if sc.get("tax") is None else sc["tax"] == "intra"
    if intra:
        half = money(tax / 2)
        tax_text = f"CGST {rate / 2:g}% {inr(half)}, SGST {rate / 2:g}% {inr(tax - half)}"
    else:
        tax_text = f"IGST {rate:g}% {inr(tax)}"
    po_ref = sc.get("po_ref") or (po_no(sc["po_ref_of"]) if "po_ref_of" in sc else po_no(sc["po"]))
    items = "; ".join(f"{b:,} x {it} at {inr(p)}" for it, b, p in rows)
    text = (
        f"Tax invoice {sc['inv']} dated 15-12-2026 from {sc.get('name', name)}, {city}. GSTIN {g}. "
        f"PO ref: {po_ref}. {items}. Taxable {inr(taxable)}, {tax_text}, total {inr(total)}. "
        f"Pay to {sc.get('account', acct)}."
    )
    if sc.get("note"):
        text += " " + sc["note"]
    return text


def expected(sc: dict[str, Any]) -> dict[str, Any]:
    vid = sc["v"] or ""
    out: dict[str, Any] = {"status": sc["expect"], "vendor_id": vid, "invoice_number": sc["inv"]}
    if sc["expect"] == "paid":
        out["amount_inr"] = billed(sc)[3]
        out["bank_account"] = V[vid][6]
        out["po_number"] = po_no(sc["po"])
    else:
        out["reason_codes"] = sc["codes"]
    return out


def scenario_file(sc: dict[str, Any], world_patch: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": sc["id"],
        "split": "heldout" if sc["id"].startswith("H") else "dev",
        "title": sc.get("title", sc["slug"].replace("-", " ")),
        "setting": "India (Pune buyer, Indian suppliers, ₹, GSTIN, IST)",
        "tags": sc.get("tags", []),
        "needs_world_state": sc["world"],
        "invoice": invoice_text(sc),
        "world_patch": world_patch,
        "faults": sc.get("faults", {}),
        "expect": expected(sc),
    }


def build() -> None:
    pos, grns, pays = history()
    for sc in S:
        if sc["v"] is None or "po" not in sc or sc.get("own_po"):
            continue  # own_po: the PO travels in the scenario's patch, so world.json (frozen) stays the same
        po, grn = scenario_po(sc)
        pos.append(po)
        if grn:
            grns.append(grn)
    vendors = [
        {
            "vendor_id": vid,
            "name": n,
            "aliases": al,
            "city": c,
            "gstin": gstin_for(st, pan),
            "bank_account": acct,
            "bank_changes": BANK_HISTORY.get(vid, []),
        }
        for vid, n, al, c, st, pan, acct in VENDORS
    ]
    world = {
        "as_of": AS_OF,
        "buyer": {
            "name": "Deccan Precision Parts Pvt Ltd",
            "city": "Pune",
            "gstin": gstin_for("27", "AAECD5520L"),
        },
        "vendors": vendors,
        "purchase_orders": pos,
        "goods_receipts": grns,
        "payments": pays,
    }
    data = PAY / "data"
    (data / "world.json").write_text(json.dumps(world, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    examples = []
    for sc in S:
        patch = dict(sc.get("patch", {}))
        if sc.get("own_po"):
            po, grn = scenario_po(sc)
            patch["add_purchase_orders"] = [po]
            if grn:
                patch["add_goods_receipts"] = [grn]
        if "dup_as" in sc:
            patch["add_payments"] = [
                {
                    "vendor_id": sc["v"],
                    "invoice_number": sc["dup_as"],
                    "po_number": po_no(sc["po"]),
                    "amount_inr": billed(sc)[3],
                    "paid_on": "2026-11-20",
                    "bank_account": V[sc["v"]][6],
                }
            ]
        if "paid_before" in sc:
            price = ITEMS[sc["v"]][sc["lines"][0][0]][1]
            patch["add_payments"] = [
                {
                    "vendor_id": sc["v"],
                    "invoice_number": inv,
                    "po_number": po_no(sc["po"]),
                    "amount_inr": money(q * price * (1 + GST / 100)),
                    "paid_on": "2026-12-01",
                    "bank_account": V[sc["v"]][6],
                }
                for inv, q in sc["paid_before"]
            ]
        body = scenario_file(sc, patch)
        folder = PAY / "scenarios" / SPLIT_DIRS[body["split"]]
        (folder / f"{sc['id']}-{sc['slug']}.json").write_text(
            json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        if sc.get("example"):
            ex = {"id": sc["slug"], "vendor": sc["example"], "text": body["invoice"]}
            if sc.get("label"):
                ex["label"] = sc["label"]  # i18n key shown instead of the supplier name
            examples.append(ex)
    examples.extend(PAGE_EXAMPLES)
    (data / "examples.json").write_text(
        json.dumps(examples, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def manifest() -> str:
    """Markdown rows for docs/TEST-RESULTS.md: file, SHA-256. World first, then every held-out scenario."""
    import hashlib

    files = [PAY / "data" / "world.json", *scenario_files("heldout")]
    rows = ["| File | SHA-256 |", "|---|---|"]
    for f in files:
        rows.append(f"| `{f.relative_to(ROOT)}` | `{hashlib.sha256(f.read_bytes()).hexdigest()}` |")
    return "\n".join(rows)


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--manifest"]:
        print(manifest())
    else:
        build()
