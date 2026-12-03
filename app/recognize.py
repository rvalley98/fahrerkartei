"""Reading the names on a protocol with a local vision model (Ollama).

The result is only a suggestion: the review page shows it next to the photo, and nothing is
counted until a person has ticked the participants and saved. Without Ollama everything works,
the participants are then ticked by hand.
"""

from __future__ import annotations

import base64
import io
import json
import re
from typing import Any, Protocol

import httpx
from PIL import Image

from . import config as C


class Unavailable(Exception):
    pass


class Recognizer(Protocol):
    enabled: bool

    def state(self) -> str: ...

    def status(self) -> tuple[bool, str]: ...

    def recognize(self, image: Image.Image) -> dict[str, Any]: ...

    def upside_down(self, image: Image.Image) -> bool: ...


PERSON_FIELDS = {
    "name": "Nachname",
    "vorname": "Vorname",
    "geburtsdatum": "Geburtsdatum TT.MM.JJJJ",
    "klassen": "Führerscheinklassen, z. B. B, BE, C1E",
    "gueltig_bis": "Ablaufdatum der befristeten Klasse TT.MM.JJJJ",
    "registernummer": "DLRG-Registernummer (Ziffern/Buchstaben)",
    "sonderrechte": "Datum der letzten Schulung §35 + §38 (Sonderrechte) TT.MM.JJJJ, sonst \"\"",
    "funk": "Tetra-BOS-Funkzeugnis/Funklehrgang: Datum oder ja/nein",
    "rsa": "Rettungsschwimmabzeichen Silber: Datum oder ja/nein",
    "anhaenger": "Datum der Einweisung/Fahrprobe mit Anhänger (Klasse BE) TT.MM.JJJJ",
    "unterschrieben": "ja oder nein",
}

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "titel": {"type": "string", "description": "gedruckter Titel des Formulars"},
        "fahrzeug": {"type": "string", "description": "Fahrzeug bzw. Funktion, auf die eingewiesen wurde, z. B. Transit GW-W, ELW 1"},
        "kennzeichen": {"type": "string", "description": "amtliches Kennzeichen des Fahrzeugs, z. B. MS-AB-1234"},
        "datum": {"type": "string", "description": "Datum der Einweisung/Unterweisung TT.MM.JJJJ"},
        "unterweiser": {"type": "string", "description": "Name der Person, die eingewiesen/unterwiesen/kontrolliert hat (Ausbilder)"},
        "thema": {"type": "string", "description": "Thema, falls kein Fahrzeug"},
        "personen": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {k: {"type": "string", "description": d} for k, d in PERSON_FIELDS.items()},
                "required": list(PERSON_FIELDS),
            },
        },
    },
    "required": ["titel", "fahrzeug", "kennzeichen", "datum", "unterweiser", "thema", "personen"],
}

PROMPT = """Das Bild ist ein Foto oder Scan eines Protokolls einer DLRG-Gliederung: Fahrereinweisung auf ein
Fahrzeug, Funktionseinweisung, Belehrung, Blaulicht-/Sonderrechtsunterweisung oder Führerscheinkontrolle.
Gedruckter Vordruck, handschriftlich ausgefüllt. Das Foto kann schräg, gedreht oder teils verschattet sein.

Zwei Arten von Vordrucken:
1. Einzelbogen für EINE eingewiesene Person (Felder wie „Name“, „Name Eingewiesener“, „Name Ausbilder“,
   „Führerschein Klasse(n)“, „Registernummer“, „letzte Schulung § 35 + § 38“, „TETRA-BOS“,
   „Rettungsschwimmabzeichen Silber“, Abhakliste, „Fahren mit Trailer (Klasse BE)“, Unterschriften).
   Dann enthält personen genau einen Eintrag – die eingewiesene Person, nicht den Ausbilder.
   Steht der Name nur handschriftlich oben auf dem Blatt, ist das die Person.
2. Liste mit mehreren Teilnehmenden (Name, Vorname, Geburtsdatum, Klasse, Unterschrift), z. B. „Teilnehmerliste
   Fahrerschulung §§35/38 StVO“: eine Zeile pro ausgefüllter Listenzeile; durchgestrichene leere Zeilen weglassen.

Regeln:
- Schreibe jeden Wert genau so ab, wie er dasteht. Nichts ergänzen, nichts raten.
- Leeres oder unleserliches Feld: leerer String "".
- Abgehakte Voraussetzung ohne Datum: "ja".
- datum: das HANDSCHRIFTLICHE Datum der Einweisung.
  Einzelbogen: steht meist UNTEN in der Zeile „Datum, Unterschrift“ (beim Ausbilder bzw. bei der eingewiesenen Person),
  sonst im Feld „Datum“ oder in der Spalte „Erledigt“. Bei zwei Terminen (Termin 1 und Termin 2 mit Trailer) gilt
  Termin 1; das Datum von Termin 2 kommt in „anhaenger“.
  Liste: steht oben im Kopf neben „Datum:“.
  Ein gedrucktes Datum oben rechts in der Ecke oder „Stand:“/„Druckdatum:“ gehört zum Vordruck – nie nehmen.
- unterweiser: der Name einer Person (Ausbilder), nie der Vereinsname (z. B. „DLRG-Greven e.V.“ ist kein Ausbilder).
- geburtsdatum nur, wenn ausdrücklich ein Geburtsdatum dasteht.
- Steht der Name in einer Spalte („Nachname, Vorname“ oder „Vorname Nachname“), trenne Nachname und Vorname.
- Erfinde keine Personen: nur Namen, die wirklich handschriftlich auf dem Blatt stehen. Kein Name lesbar: personen leer.
- unterschrieben: "ja", wenn die Person unterschrieben hat, sonst "nein".

Antworte nur mit JSON nach dem vorgegebenen Schema."""


def _image_b64(image: Image.Image, max_side: int = 2000) -> str:
    im = image.convert("RGB")  # colour: blue ink stands out from the printed form
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


def _s(value: Any) -> str:
    return "" if value is None else str(value).strip()


def split_name(name: str, vorname: str) -> tuple[str, str]:
    """The model sometimes puts the whole name into "name": "Muster, Max" or "Muster Max"
    with vorname "Max" -> ("Muster", "Max")."""
    if "," in name:
        last, first = (p.strip() for p in name.split(",", 1))
        return last, vorname if vorname and vorname != first else first
    if vorname and name.endswith(" " + vorname):
        return name[: -len(vorname)].strip(), vorname
    if vorname and name.startswith(vorname + " "):
        return name[len(vorname):].strip(), vorname
    return name, vorname


_VORNAMEN: set[str] | None = None


def _is_first_name(word: str) -> bool:
    global _VORNAMEN
    if _VORNAMEN is None:
        from pathlib import Path
        text = (Path(__file__).with_name("vornamen.txt")).read_text("utf-8")
        _VORNAMEN = {w.casefold() for line in text.splitlines() if not line.startswith("#") for w in line.split()}
    return word.strip(".").casefold() in _VORNAMEN


def split_list_names(rows: list[dict[str, str]]) -> None:
    """Lists have one column for the whole name; people write "Name Vorname" or "Vorname Name".
    Rows without vorname are split: a known first name decides the order, otherwise the order
    most rows of the same list use (default: Name first, like the printed "Name, Vorname")."""
    for r in rows:  # "Frau Meier", "Herr Schulz"
        r["name"] = re.sub(r"^(frau|herr|hr\.|fr\.)\s+", "", r["name"], flags=re.I).strip()
    votes = 0  # > 0: first name first
    todo = []
    for r in rows:
        words = r["name"].split()
        if r["vorname"]:
            continue
        if len(words) == 1:
            if _is_first_name(words[0]):
                r["name"], r["vorname"] = "", words[0]
            continue
        first, last = _is_first_name(words[0]), _is_first_name(words[-1])
        order = 1 if first and not last else -1 if last and not first else 0
        votes += order
        todo.append((r, words, order))
    for r, words, order in todo:
        if (order or (1 if votes > 0 else -1)) > 0:
            r["vorname"], r["name"] = words[0], " ".join(words[1:])
        else:
            r["name"], r["vorname"] = " ".join(words[:-1]), words[-1]


def clean(raw: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for row in raw.get("personen") or []:
        if not isinstance(row, dict):
            continue
        r = {k: _s(row.get(k)) for k in PERSON_FIELDS}
        r["name"], r["vorname"] = split_name(r["name"], r["vorname"])
        if r["name"] or r["vorname"]:
            rows.append(r)
    split_list_names(rows)
    out = {k: _s(raw.get(k)) for k in ("titel", "fahrzeug", "kennzeichen", "datum", "unterweiser", "thema")}
    if re.search(r"\be\.\s?V\.|\bDLRG\b|Ortsgruppe|Gliederung", out["unterweiser"], re.I):
        out["unterweiser"] = ""  # the club's name printed on the form, not the instructor
    out["personen"] = rows
    return out


ORIENT_PROMPT = """Steht der gedruckte Text auf diesem Foto richtig herum (lesbar von links nach rechts,
oben nach unten) oder auf dem Kopf (um 180 Grad gedreht)? Antworte nur mit JSON."""
ORIENT_SCHEMA = {"type": "object", "properties": {"lage": {"type": "string", "enum": ["richtig", "kopf"]}}, "required": ["lage"]}


DATE_SLOTS = {
    "unterschrift_ausbilder": "handschriftliches Datum unten in der Zeile „Datum, Unterschrift“ beim Ausbilder (Termin 1)",
    "unterschrift_eingewiesener": "handschriftliches Datum unten in der Zeile „Datum, Unterschrift“ bei der eingewiesenen Person (Termin 1)",
    "erledigt": "handschriftliches Datum, das in der Spalte „Erledigt“ bei den abgehakten Punkten steht",
    "feld_datum": "handschriftliches Datum im Feld „Datum“ oben im Formular",
}
DATES_PROMPT = """Auf diesem Formular (Einweisungsprotokoll) stehen handschriftliche Datumsangaben. Lies diese vier ab,
jeweils genau so wie geschrieben (z. B. 12.10.18). Steht dort kein handschriftliches Datum: "".
Gedruckte Daten (Stand, Druckdatum, Datum oben rechts in der Ecke) NICHT nehmen. Antworte nur mit JSON.""" + "\n" + "\n".join(
    f"- {k}: {d}" for k, d in DATE_SLOTS.items())
DATES_SCHEMA = {"type": "object", "properties": {k: {"type": "string", "description": d} for k, d in DATE_SLOTS.items()},
                "required": list(DATE_SLOTS)}


def pick_date(slots: dict[str, Any]) -> str:
    """The date of the briefing: at the signatures at the bottom first, then the "Erledigt"
    column, then the "Datum" field."""
    from .klassen import parse_date
    for k in DATE_SLOTS:
        d = parse_date(_s(slots.get(k)))
        if d:
            return d.strftime("%d.%m.%Y")
    return ""


class NoneRecognizer:
    enabled = False

    def state(self) -> str:
        return "aus"

    def status(self) -> tuple[bool, str]:
        return False, "Erkennung aus – Teilnehmer werden von Hand angehakt"

    def recognize(self, image):
        raise Unavailable("Erkennung aus")

    def upside_down(self, image):
        raise Unavailable("Erkennung aus")


class OllamaRecognizer:
    enabled = True

    def __init__(self, url: str = C.OLLAMA_URL, model: str = C.OLLAMA_MODEL, timeout: float = C.OLLAMA_TIMEOUT):
        self.url, self.model, self.timeout = url, model, timeout

    def state(self) -> str:
        """"ok", "offline" (Ollama not running/installed) or "modell" (model not downloaded)."""
        try:
            r = httpx.get(f"{self.url}/api/tags", timeout=5)
            r.raise_for_status()
        except httpx.HTTPError:
            return "offline"
        names = {m.get("name") for m in r.json().get("models", [])}
        return "ok" if self.model in names or f"{self.model}:latest" in names else "modell"

    def status(self) -> tuple[bool, str]:
        st = self.state()
        if st == "offline":
            return False, "Namenserkennung nicht erreichbar"
        if st == "modell":
            return False, "Erkennungsmodell fehlt"
        return True, "Namenserkennung bereit"

    def _ask(self, prompt: str, schema: dict[str, Any], image: Image.Image, max_side: int,
             max_tokens: int = 3000) -> dict[str, Any]:
        ok, msg = self.status()
        if not ok:
            raise Unavailable(msg)
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt, "images": [_image_b64(image, max_side)]}],
            "format": schema,
            "stream": False,
            # a cap on the answer: small vision models can fall into repeating list items forever
            "options": {"temperature": 0, "num_predict": max_tokens, "repeat_penalty": 1.1},
        }
        try:
            r = httpx.post(f"{self.url}/api/chat", json=body, timeout=httpx.Timeout(self.timeout, connect=10))
            r.raise_for_status()
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise Unavailable(str(e)) from e
        content = r.json()["message"]["content"]
        try:
            return json.loads(content)
        except json.JSONDecodeError:  # cut off at the cap: keep what is complete
            cut = content[: content.rfind("}") + 1]
            for tail in ("]}", "]}]}", "}]}"):
                try:
                    return json.loads(cut + tail)
                except json.JSONDecodeError:
                    continue
            raise

    def recognize(self, image: Image.Image) -> dict[str, Any]:
        result = clean(self._ask(PROMPT, SCHEMA, image, 2000))
        if len(result["personen"]) <= 1:  # single-person form: ask for the date separately
            picked = pick_date(self._ask(DATES_PROMPT, DATES_SCHEMA, image, 2000, max_tokens=200))
            if picked:
                result["datum"] = picked
        return result

    def upside_down(self, image: Image.Image) -> bool:
        """Cheap question on a small image - for pages turned by 90° to tell 90 from 270."""
        return self._ask(ORIENT_PROMPT, ORIENT_SCHEMA, image, 900).get("lage") == "kopf"


def from_config() -> Recognizer:
    return OllamaRecognizer() if C.RECOGNIZER == "ollama" else NoneRecognizer()
