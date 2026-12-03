"""Excel file of the Kartei: what is due, all drivers, all Termine with their participants."""

from __future__ import annotations

import datetime as dt
import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import faellig as FA
from . import klassen as K
from . import store

FILL = {FA.UEBERFAELLIG: "F8D7DA", FA.MANGEL: "F8D7DA", FA.FEHLT: "FFF3CD", FA.BALD: "FFF3CD", FA.OK: "D4EDDA"}


def _sheet(wb: Workbook, title: str, header: list[str], rows: list[list[Any]], first: bool = False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="E9E9E4")
    for r in rows:
        ws.append(r)
    for i, h in enumerate(header, 1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if r[i - 1] is not None] + [8])
        ws.column_dimensions[get_column_letter(i)].width = min(width + 2, 60)
        for cell in ws[get_column_letter(i)][1:]:
            if isinstance(cell.value, dt.date):
                cell.number_format = "DD.MM.YYYY"
            cell.alignment = Alignment(vertical="top", wrap_text=width > 60)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def build(data: dict[str, Any], today: dt.date) -> bytes:
    fahrer = {f["id"]: f for f in data["fahrer"]}
    fahrzeuge = {v["id"]: v for v in data["fahrzeuge"]}
    wb = Workbook()

    items = FA.all_items(data, today)
    ws = _sheet(wb, "Fällig", ["Fahrer", "Was", "Zuletzt", "Fällig am", "Status", "Hinweis"], [
        [store.full_name(fahrer[it["fahrer_id"]]), it["was"], it["letzte"], it["faellig"],
         FA.STATUS_LABEL[it["status"]], it["hinweis"]] for it in items], first=True)
    for row, it in zip(ws.iter_rows(min_row=2), items):
        row[4].fill = PatternFill("solid", fgColor=FILL[it["status"]])

    rows = []
    for f in sorted(data["fahrer"], key=store.full_name):
        its = {it["typ"]: it for it in FA.items_for(f, data["termine"], data["einstellungen"], today)}
        keys = [s for s in f.get("schluessel", []) if not s.get("rueckgabe")]
        frei = [v["fahrzeug"]["bezeichnung"] for v in FA.vehicles_for(f, data["fahrzeuge"], data["termine"], today) if v["frei"]]
        fs, bl = its.get("fs"), its.get("blaulicht")
        rows.append([
            f.get("name"), f.get("vorname"), K.parse_date(f.get("geburtsdatum")), K.label(f),
            ", ".join(f"{e['klasse']} bis {K.parse_date(e['gueltig_bis']).strftime('%d.%m.%Y')}"
                      for e in f.get("klassen", []) if K.parse_date(e.get("gueltig_bis"))),
            fs["letzte"] if fs else None, fs["faellig"] if fs else None,
            ("ja" if f.get("blaulicht", True) else "nein"),
            bl["letzte"] if bl else None, bl["faellig"] if bl else None,
            "ja" if keys else "nein", ", ".join(" ".join(p for p in (s.get("bezeichnung"), s.get("nummer")) if p) for s in keys),
            ", ".join(frei), "aktiv" if f.get("aktiv", True) else "inaktiv", f.get("bemerkung", ""),
        ])
    _sheet(wb, "Fahrer", ["Name", "Vorname", "Geburtsdatum", "Klassen", "Befristet", "FS-Kontrolle zuletzt",
                          "FS-Kontrolle fällig", "Sonderrechte", "Blaulicht zuletzt", "Blaulicht fällig",
                          "Schlüssel", "Welche Schlüssel", "Freigegebene Fahrzeuge", "Status", "Bemerkung"], rows)

    rows = []
    for t in sorted(data["termine"], key=lambda t: t.get("datum") or "", reverse=True):
        names = [store.full_name(fahrer[i]) for i in t.get("teilnehmer", []) if i in fahrer]
        rows.append([K.parse_date(t.get("datum")), store.ARTEN.get(t["art"], t["art"]), t.get("thema", ""),
                     ", ".join(fahrzeuge[v]["bezeichnung"] for v in t.get("fahrzeuge", []) if v in fahrzeuge),
                     t.get("unterweiser", ""), len(names), "; ".join(names), len(t.get("dateien", []))])
    _sheet(wb, "Termine", ["Datum", "Art", "Thema", "Fahrzeuge", "Durchgeführt von", "Anzahl", "Teilnehmer", "Seiten Nachweis"], rows)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
