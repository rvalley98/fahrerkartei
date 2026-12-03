"""What is due: Führerscheinkontrolle, Blaulichtunterweisung and expiring licence classes.

Pure functions, `today` is always passed in. Two ways to count (setting "modus"):

- "abstand": due n months after the last one (6 months -> the check of 15.03. is due again on
  15.09.). Month ends are clamped (31.08. + 6 months -> 28./29.02.).
- "kalender": once per period (6 months = per half-year, 12 = per calendar year). Due at the end
  of the period after the one of the last check (check in March -> due 31.12.).

Never done counts as overdue. Only Termine with a date count; the date is that of the protocol,
not the day it was uploaded. Fahrer-/Fahrzeugeinweisungen and other Belehrungen have no cadence.
"""

from __future__ import annotations

import calendar
import datetime as dt
from typing import Any

from . import klassen as K

UEBERFAELLIG, BALD, OK, FEHLT, MANGEL = "ueberfaellig", "bald", "ok", "fehlt", "mangel"
STATUS_LABEL = {UEBERFAELLIG: "überfällig", BALD: "bald fällig", OK: "erledigt", FEHLT: "Angabe fehlt", MANGEL: "Mangel"}
STATUS_ORDER = {MANGEL: 0, UEBERFAELLIG: 1, FEHLT: 2, BALD: 3, OK: 4}
TYP_LABEL = {"fs": "Führerscheinkontrolle", "blaulicht": "Blaulichtunterweisung", "klasse": "Ablauf Führerscheinklasse"}
KLASSEN_VORWARNUNG = 90  # renewing C/CE needs a medical examination: warn early


def add_months(d: dt.date, months: int) -> dt.date:
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def period_end(d: dt.date, months: int) -> dt.date:
    """Last day of the calendar period (quarter / half-year / year for 3 / 6 / 12) holding d."""
    months = months if months in (1, 2, 3, 4, 6, 12) else 12
    end_month = ((d.month - 1) // months + 1) * months
    return dt.date(d.year, end_month, calendar.monthrange(d.year, end_month)[1])


def next_due(last: dt.date, months: int, modus: str) -> dt.date:
    if modus == "kalender":
        return period_end(period_end(last, months) + dt.timedelta(days=1), months)
    return add_months(last, months)


def _status(due: dt.date | None, today: dt.date, warn_days: int) -> str:
    if due is None or due < today:
        return UEBERFAELLIG
    return BALD if due <= today + dt.timedelta(days=warn_days) else OK


def last_termin(fahrer_id: str, termine: list[dict[str, Any]], art: str) -> dict[str, Any] | None:
    best = None
    for t in termine:
        if t.get("art") != art or fahrer_id not in t.get("teilnehmer", []):
            continue
        d = K.parse_date(t.get("datum"))
        if d and (best is None or d > best[0]):
            best = (d, t)
    return best[1] if best else None


def items_for(fahrer: dict[str, Any], termine: list[dict[str, Any]], settings: dict[str, Any],
              today: dt.date) -> list[dict[str, Any]]:
    """Due items of one driver (inactive drivers have none)."""
    if not fahrer.get("aktiv", True):
        return []
    warn = int(settings.get("vorwarnung_tage") or 0)
    modus = settings.get("modus", "abstand")
    out = []

    def item(typ: str, **kw: Any) -> dict[str, Any]:
        base = {"fahrer_id": fahrer["id"], "typ": typ, "was": TYP_LABEL[typ], "letzte": None,
                "faellig": None, "hinweis": "", "termin_id": None}
        base.update(kw)
        return base

    plans = [("fs", int(settings.get("fs_monate") or 6))]
    if fahrer.get("blaulicht", True):
        plans.append(("blaulicht", int(settings.get("blaulicht_monate") or 12)))
    for art, months in plans:
        t = last_termin(fahrer["id"], termine, art)
        if t is None:
            out.append(item(art, status=UEBERFAELLIG, hinweis="noch nie erfasst"))
            continue
        last = K.parse_date(t["datum"])
        due = next_due(last, months, modus)
        it = item(art, letzte=last, faellig=due, status=_status(due, today, warn), termin_id=t["id"])
        mangel = (t.get("maengel") or {}).get(fahrer["id"], "").strip()
        if art == "fs" and mangel:
            it.update(status=MANGEL, hinweis=mangel)
        out.append(it)

    for e in fahrer.get("klassen", []):
        bis = K.parse_date(e.get("gueltig_bis"))
        if bis:
            st = _status(bis, today, KLASSEN_VORWARNUNG)  # valid through its last day
            out.append(item("klasse", was=f"Klasse {e['klasse']} gültig bis", faellig=bis, status=st,
                            hinweis="abgelaufen" if bis < today else ""))
        elif e.get("klasse") in K.BEFRISTET:
            out.append(item("klasse", was=f"Klasse {e['klasse']} gültig bis", status=FEHLT,
                            hinweis="Ablaufdatum eintragen (befristete Klasse)"))
    return out


def all_items(data: dict[str, Any], today: dt.date) -> list[dict[str, Any]]:
    items = []
    for f in data["fahrer"]:
        items += items_for(f, data["termine"], data["einstellungen"], today)
    return sorted(items, key=sort_key)


def sort_key(it: dict[str, Any]) -> tuple:
    return (STATUS_ORDER[it["status"]], it["faellig"] or dt.date.min, it["typ"])


def worst(items: list[dict[str, Any]]) -> str:
    return min((it["status"] for it in items), key=STATUS_ORDER.get, default=OK)


def vehicles_for(fahrer: dict[str, Any], fahrzeuge: list[dict[str, Any]], termine: list[dict[str, Any]],
                 today: dt.date) -> list[dict[str, Any]]:
    """Per active vehicle: date of the driver's latest Fahrzeugeinweisung and whether the class fits.
    `frei` = briefed and the class (still) fits."""
    out = []
    for v in fahrzeuge:
        if not v.get("aktiv", True):
            continue
        last = None
        for t in termine:
            if t.get("art") == "fahrzeug" and v["id"] in t.get("fahrzeuge", []) and fahrer["id"] in t.get("teilnehmer", []):
                d = K.parse_date(t.get("datum"))
                if d and (last is None or d > last):
                    last = d
        ok = K.covers(fahrer, v.get("klasse", ""), today)
        out.append({"fahrzeug": v, "eingewiesen": last, "klasse_ok": ok, "frei": bool(last) and ok})
    return out
