"""Recognised names -> drivers in the Kartei (fuzzy, both name orders, umlauts spelled out)."""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any

from .klassen import parse_date

THRESHOLD = 0.82   # handwriting: "Mustermann" read as "Musterman" still matches
MARGIN = 0.05      # the best match must be clearly better than the second best


def norm(text: str) -> str:
    t = (text or "").casefold()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(a, b)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z]", " ", t).split())


def _ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def score(row: dict[str, str], fahrer: dict[str, Any]) -> float:
    """Name similarity 0..1 (surname and first name compared separately, also swapped); the same
    birth date counts as a near-certain match (handwritten surnames are often hard to read,
    dates much less), a different one lowers the score."""
    rn, rv = norm(row.get("name", "")), norm(row.get("vorname", ""))
    fn, fv = norm(fahrer.get("name", "")), norm(fahrer.get("vorname", ""))
    if not (rn or rv) or not (fn or fv):
        return 0.0
    if rn and rv and fn and fv:
        s = max((_ratio(rn, fn) + _ratio(rv, fv)) / 2, (_ratio(rn, fv) + _ratio(rv, fn)) / 2)
    else:  # only one field read: compare the whole name in both orders
        read = f"{rn} {rv}".strip()
        s = max(_ratio(read, f"{fn} {fv}".strip()), _ratio(read, f"{fv} {fn}".strip()))
    a, b = parse_date(row.get("geburtsdatum")), parse_date(fahrer.get("geburtsdatum"))
    if a and b:
        s = min(1.0, s + 0.3) if a == b else s - 0.2
    ra, rb = (re.sub(r"\W", "", x or "").upper() for x in (row.get("registernummer"), fahrer.get("registernummer")))
    if len(ra) >= 5 and ra == rb:  # DLRG register number
        s = min(1.0, s + 0.3)
    return s


def best(row: dict[str, str], fahrer: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, float]:
    ranked = sorted(((score(row, f), f) for f in fahrer), key=lambda x: x[0], reverse=True)
    if not ranked or ranked[0][0] < THRESHOLD:
        return None, ranked[0][0] if ranked else 0.0
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < MARGIN:
        return None, ranked[0][0]  # two drivers fit about equally: let the person decide
    return ranked[0][1], ranked[0][0]


def suggestions(personen: list[dict[str, str]], fahrer: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each recognised row with the matching driver id (or None)."""
    out = []
    for i, row in enumerate(personen):
        f, s = best(row, fahrer)
        out.append({**row, "index": i, "fahrer_id": f["id"] if f else None, "score": round(s, 2)})
    return out
