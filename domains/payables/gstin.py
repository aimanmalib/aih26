"""GSTIN structure and check-character validation (pure function, no network).

A GSTIN has 15 characters: a two-digit state code, a ten-character PAN, an entity code, the letter Z and a
check character computed from the first fourteen (base-36 weighted sum, weights 1 and 2 alternating).
"""

from __future__ import annotations

import re
import string

ALPHABET = string.digits + string.ascii_uppercase
PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

# State and union-territory codes used in GSTINs (first two digits). Each code is checked against a real
# registration that a listed company publishes itself: tests/data/real_gstins.csv, one row per code, with the
# source document.
STATES = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
}


def check_character(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = ALPHABET.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return ALPHABET[(36 - total % 36) % 36]


def validate(gstin: str) -> dict[str, object]:
    value = gstin.strip().upper()
    if not PATTERN.match(value):
        return {
            "gstin": value,
            "valid": False,
            "reason": "structure: expected 15 characters like 27AAACD1234F1Z5",
        }
    state = STATES.get(value[:2])
    if state is None:
        return {"gstin": value, "valid": False, "reason": f"unknown state code {value[:2]}"}
    expected = check_character(value[:14])
    if value[14] != expected:
        return {
            "gstin": value,
            "valid": False,
            "reason": f"check character is {value[14]}, expected {expected}",
        }
    return {"gstin": value, "valid": True, "state": state, "pan": value[2:12]}
