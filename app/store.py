"""All data in one file: DATA_DIR/kartei.json (a club has tens of drivers, not thousands).

    fahrer      people who drive club vehicles (classes, keys, Blaulicht yes/no, active/inactive)
    fahrzeuge   vehicles with the licence class they need
    termine     one Führerscheinkontrolle / Unterweisung / Einweisung with date, participants
                and the photos or scans of its protocol
    einstellungen  intervals and warning period (see faellig.py)

Writes are atomic (temp file + rename) and serialised by a lock - the recognition thread and
the web UI share the file. Once a day the previous state is copied to sicherung/.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import shutil
import threading
import uuid
from typing import Any, Callable

from . import config as C

LOCK = threading.RLock()
KEEP_BACKUPS = 30

ARTEN = {
    "fs": "Führerscheinkontrolle",
    "blaulicht": "Blaulichtunterweisung",
    "fahrer": "Fahrereinweisung",
    "fahrzeug": "Fahrzeugeinweisung",
    "sonstige": "Sonstige Belehrung",
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "fs_monate": 6,          # Führerscheinkontrolle: 2x im Jahr
    "blaulicht_monate": 12,  # Blaulichtunterweisung: 1x im Jahr
    "modus": "abstand",      # "abstand": n months after the last one; "kalender": once per half-year / year
    "vorwarnung_tage": 30,   # "bald fällig" this many days before
    "organisation": "",      # shown on the print view
}

EMPTY: dict[str, Any] = {"version": 1, "fahrer": [], "fahrzeuge": [], "termine": [], "einstellungen": {}}


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def load() -> dict[str, Any]:
    with LOCK:
        try:
            data = json.loads(C.KARTEI.read_text("utf-8"))
        except FileNotFoundError:
            data = copy.deepcopy(EMPTY)
        for key, value in EMPTY.items():
            data.setdefault(key, copy.deepcopy(value))
        data["einstellungen"] = {**DEFAULT_SETTINGS, **data["einstellungen"]}
        return data


def _backup() -> None:
    if not C.KARTEI.exists():
        return
    C.SICHERUNG.mkdir(parents=True, exist_ok=True)
    target = C.SICHERUNG / f"kartei-{dt.date.today().isoformat()}.json"
    if not target.exists():
        shutil.copy2(C.KARTEI, target)
        for old in sorted(C.SICHERUNG.glob("kartei-*.json"))[:-KEEP_BACKUPS]:
            old.unlink(missing_ok=True)


def save(data: dict[str, Any]) -> None:
    with LOCK:
        C.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _backup()
        tmp = C.KARTEI.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, C.KARTEI)


def update(fn: Callable[[dict[str, Any]], Any]) -> Any:
    """Load, modify and save under the lock; returns what fn returns."""
    with LOCK:
        data = load()
        result = fn(data)
        save(data)
        return result


def find(items: list[dict[str, Any]], item_id: str) -> dict[str, Any]:
    for item in items:
        if item.get("id") == item_id:
            return item
    raise KeyError(item_id)


def full_name(f: dict[str, Any]) -> str:
    return ", ".join(p for p in (f.get("name", ""), f.get("vorname", "")) if p) or "(ohne Namen)"


def new_fahrer(**values: Any) -> dict[str, Any]:
    f = {
        "id": new_id(), "name": "", "vorname": "", "geburtsdatum": "", "telefon": "",
        "fuehrerschein_nr": "", "registernummer": "", "funk": "", "rsa": "", "klassen": [], "blaulicht": True, "aktiv": True,
        "ausgeschieden": "", "bemerkung": "", "schluessel": [], "dokumente": [], "created": now(),
    }
    f.update(values)
    return f


def new_termin(art: str, **values: Any) -> dict[str, Any]:
    t = {
        "id": new_id(), "art": art, "datum": "", "unterweiser": "", "thema": "", "fahrzeuge": [],
        "teilnehmer": [], "maengel": {}, "dateien": [], "erkennung": None, "created": now(),
    }
    t.update(values)
    return t
