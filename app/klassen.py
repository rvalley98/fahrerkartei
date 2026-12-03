"""Driving licence classes (Fahrerlaubnisklassen) and which ones include others.

C1, C1E, C, CE and the D classes are limited to 5 years in Germany - their expiry date is entered
as printed on the licence (field 4b / column 11), never calculated.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

KLASSEN = ("AM", "A1", "A2", "A", "B", "B96", "BE", "C1", "C1E", "C", "CE",
           "D1", "D1E", "D", "DE", "L", "T", "FW 4,75 t", "FW 7,5 t")
# limited by law: an expiry date belongs to them (FW = Feuerwehr-/Rettungsdienst-Fahrberechtigung)
BEFRISTET = {"C1", "C1E", "C", "CE", "D1", "D1E", "D", "DE"}

# class -> classes it directly includes (FeV §6 (3), simplified to what matters for vehicles)
_INCLUDES = {
    "A": {"A2"}, "A2": {"A1"}, "A1": {"AM"},
    "B": {"AM", "L"}, "B96": {"B"}, "BE": {"B96"},
    "C1": {"B"}, "C1E": {"C1", "BE"}, "C": {"C1"}, "CE": {"C", "C1E", "T"},
    "D1": {"B"}, "D1E": {"D1", "BE"}, "D": {"D1"}, "DE": {"D", "D1E"},
    "T": {"AM", "L"}, "FW 7,5 t": {"FW 4,75 t"},
}


def normalize(text: str) -> str:
    """'c1 e' / 'C1E' / 'Kl. ce' -> canonical spelling, '' when unknown."""
    t = re.sub(r"^(klasse|kl\.?)\s*", "", (text or "").strip(), flags=re.I)
    compact = re.sub(r"[\s.]", "", t).upper()
    for k in KLASSEN:
        if compact == re.sub(r"[\s.,]", "", k).upper() or compact == k.replace(" ", "").upper():
            return k
    if compact.startswith("FW"):
        return "FW 7,5 t" if "7" in compact else "FW 4,75 t"
    return ""


# old German licence classes (before 1999) -> the classes they were converted into
ALT = {"1": ["A", "A1", "AM"], "1A": ["A2", "A1", "AM"], "1B": ["A1", "AM"],
       "2": ["CE", "C1E", "C", "C1", "BE", "B", "AM", "L", "T"],
       "3": ["C1E", "C1", "BE", "B", "AM", "L"], "4": ["AM"], "5": ["L"]}


def split(text: str) -> list[str]:
    """'B, BE, C1E', 'B BE C1E' or 'BE/C1E' -> ['B', 'BE', 'C1E'] (unknown parts dropped);
    an old class ('B/3', 'Kl. 3') is converted into today's classes."""
    out: list[str] = []
    for part in re.split(r"[,;/+]|\s+(?=[A-Za-z0-9])", text or ""):
        old = re.sub(r"^(klasse|kl\.?)\s*", "", part.strip(), flags=re.I).upper()
        for k in ALT.get(old, []):
            if k not in out:
                out.append(k)
        k = normalize(part)
        if k and k not in out:
            out.append(k)
    return out


def closure(classes: set[str]) -> set[str]:
    seen = set(classes)
    todo = list(classes)
    while todo:
        for inc in _INCLUDES.get(todo.pop(), ()):
            if inc not in seen:
                seen.add(inc)
                todo.append(inc)
    return seen


def valid(entry: dict[str, Any], today: dt.date) -> bool:
    bis = parse_date(entry.get("gueltig_bis"))
    return bis is None or bis >= today


def held(fahrer: dict[str, Any], today: dt.date) -> set[str]:
    """Classes the driver may drive today (expired ones excluded, included classes added)."""
    return closure({e["klasse"] for e in fahrer.get("klassen", []) if e.get("klasse") and valid(e, today)})


def covers(fahrer: dict[str, Any], needed: str, today: dt.date) -> bool:
    return not needed or needed in held(fahrer, today)


def label(fahrer: dict[str, Any]) -> str:
    return ", ".join(e["klasse"] for e in sort(fahrer.get("klassen", [])))


def sort(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    order = {k: i for i, k in enumerate(KLASSEN)}
    return sorted(entries, key=lambda e: order.get(e.get("klasse"), 99))


def parse_date(value: Any, zukunft: bool = False) -> dt.date | None:
    """ISO (2026-03-01) or German (1.3.2026, 01.03.26) -> date. Two-digit years: in the past
    (protocol dates, birthdays) unless zukunft=True (expiry dates: "30" = 2030)."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        pass
    m = re.fullmatch(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{2}|\d{4})", text)
    if not m:
        return None
    d, mth, y = (int(g) for g in m.groups())
    if y < 100:
        y += 2000 if zukunft or y <= dt.date.today().year % 100 + 1 else 1900
    try:
        return dt.date(y, mth, d)
    except ValueError:
        return None
