"""Web UI on 127.0.0.1: overview of what is due, drivers, Termine with protocol photos, vehicles."""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import threading
import urllib.parse
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.datastructures import UploadFile as FormFile

from . import config as C
from . import export
from . import faellig as FA
from . import images
from . import klassen as K
from . import match
from . import store
from .recognize import from_config
from .worker import Worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("app")
state: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    C.ensure_dirs()
    rec = from_config()
    state["recognizer"] = rec
    if os.environ.get("WORKER", "1") == "1":
        w = Worker(rec)
        w.start()
        state["worker"] = w
    yield
    if "worker" in state:
        state["worker"].stop()


app = FastAPI(lifespan=lifespan)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def _datum(value: Any) -> str:
    d = value if isinstance(value, dt.date) else K.parse_date(value)
    return d.strftime("%d.%m.%Y") if d else "–"


templates.env.filters["datum"] = _datum
templates.env.globals.update(ARTEN=store.ARTEN, STATUS_LABEL=FA.STATUS_LABEL, KLASSEN=K.KLASSEN,
                             BEFRISTET=K.BEFRISTET, name=store.full_name, klassen_label=K.label,
                             version=C.VERSION, coffee_url=C.COFFEE_URL)


def today() -> dt.date:
    return dt.date.today()


# --- recognition status / model download (as in Dotationslisten) ------------------------------

pull_state: dict[str, Any] = {"running": False, "percent": None, "step": "", "error": ""}


def _status() -> dict[str, Any]:
    rec = state.get("recognizer")
    ollama = rec.state() if rec else "aus"
    ok, msg = rec.status() if rec else (False, "Erkennung aus")
    busy = sum(1 for t in store.load()["termine"] if (t.get("erkennung") or {}).get("status") in ("wartet", "laeuft"))
    return {"recog_ok": ok, "recog_msg": msg, "recog_enabled": bool(rec and rec.enabled), "ollama": ollama,
            "ollama_source": C.OLLAMA_SOURCE, "model": C.OLLAMA_MODEL, "pull": pull_state, "busy": busy}


def _pull_run() -> None:
    pull_state.update(running=True, percent=0, step="Start", error="")
    try:
        with httpx.stream("POST", f"{C.OLLAMA_URL}/api/pull", json={"model": C.OLLAMA_MODEL},
                          timeout=httpx.Timeout(None, connect=10)) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                msg = json.loads(line)
                if msg.get("error"):
                    raise RuntimeError(msg["error"])
                pull_state["step"] = msg.get("status", "")
                if msg.get("total"):
                    pull_state["percent"] = int(100 * (msg.get("completed") or 0) / msg["total"])
    except Exception as e:
        log.exception("Modell laden")
        pull_state["error"] = str(e)
    finally:
        pull_state["running"] = False


@app.post("/ollama/pull")
def ollama_pull(request: Request):
    if not pull_state["running"]:
        threading.Thread(target=_pull_run, daemon=True).start()
    return RedirectResponse(request.headers.get("referer") or "/", 303)


@app.get("/health")
def health():
    return {"app": "fahrerkartei", "version": C.VERSION, "ollama": C.OLLAMA_SOURCE, "ollama_url": C.OLLAMA_URL}


def render(request: Request, template: str, **ctx: Any):
    return templates.TemplateResponse(request, template, {"status": _status(), "heute": today(), **ctx})


def back(url: str, msg: str = "") -> RedirectResponse:
    if msg:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode({"msg": msg})
    return RedirectResponse(url, 303)


def _files(form) -> list[FormFile]:
    return [f for f in form.getlist("dateien") if isinstance(f, FormFile) and f.filename]


async def _store_files(form) -> tuple[list[dict[str, Any]], list[str]]:
    stored, errors = [], []
    for f in _files(form):
        try:
            stored += images.store_upload(await f.read(), f.filename)
        except images.BadFile as e:
            errors.append(str(e))
    return stored, errors


def _s(form, key: str) -> str:
    return str(form.get(key) or "").strip()


def _iso(form, key: str) -> str:
    d = K.parse_date(_s(form, key))
    return d.isoformat() if d else ""


# --- overview ----------------------------------------------------------------------------------

@app.get("/")
def overview(request: Request, typ: str = "alle", zeige: str = "offen"):
    data = store.load()
    items = FA.all_items(data, today())
    counts = {t: {s: sum(1 for i in items if i["typ"] == t and i["status"] == s) for s in FA.STATUS_ORDER}
              for t in ("fs", "blaulicht", "klasse")}
    shown = [i for i in items if (typ == "alle" or i["typ"] == typ) and (zeige == "alle" or i["status"] != FA.OK)]
    fahrer = {f["id"]: f for f in data["fahrer"]}
    unchecked = _pending(data)
    return render(request, "uebersicht.html", items=shown, counts=counts, fahrer=fahrer, typ=typ, zeige=zeige,
                  aktiv=sum(1 for f in data["fahrer"] if f.get("aktiv", True)), unchecked=unchecked,
                  msg=request.query_params.get("msg", ""))


# --- drivers -----------------------------------------------------------------------------------

def _fahrer_rows(data: dict[str, Any], zeige: str) -> list[dict[str, Any]]:
    rows = []
    for f in sorted(data["fahrer"], key=lambda f: store.full_name(f).casefold()):
        if zeige == "aktiv" and not f.get("aktiv", True) or zeige == "inaktiv" and f.get("aktiv", True):
            continue
        its = {i["typ"]: i for i in FA.items_for(f, data["termine"], data["einstellungen"], today()) if i["typ"] != "klasse"}
        kl = [i for i in FA.items_for(f, data["termine"], data["einstellungen"], today()) if i["typ"] == "klasse"]
        rows.append({"f": f, "fs": its.get("fs"), "blaulicht": its.get("blaulicht"), "klassen_status": FA.worst(kl),
                     "schluessel": [s for s in f.get("schluessel", []) if not s.get("rueckgabe")],
                     "fahrzeuge": [v for v in FA.vehicles_for(f, data["fahrzeuge"], data["termine"], today()) if v["frei"]],
                     "einweisung": FA.last_termin(f["id"], data["termine"], "fahrer")})
    return rows


@app.get("/fahrer")
def fahrer_list(request: Request, zeige: str = "aktiv", q: str = ""):
    data = store.load()
    rows = _fahrer_rows(data, zeige)
    if q:
        rows = [r for r in rows if q.casefold() in store.full_name(r["f"]).casefold()]
    return render(request, "fahrer_liste.html", rows=rows, zeige=zeige, q=q)


def _fahrer_from_form(f: dict[str, Any], form) -> None:
    for key in ("name", "vorname", "telefon", "fuehrerschein_nr", "registernummer", "funk", "rsa", "bemerkung"):
        f[key] = _s(form, key)
    f["geburtsdatum"] = _iso(form, "geburtsdatum")
    f["blaulicht"] = form.get("blaulicht") == "1"
    f["aktiv"] = form.get("aktiv") == "1"
    f["ausgeschieden"] = "" if f["aktiv"] else (_iso(form, "ausgeschieden") or f.get("ausgeschieden") or today().isoformat())
    f["klassen"] = [{"klasse": k, "gueltig_bis": _iso(form, f"kb_{i}")}
                    for i, k in enumerate(K.KLASSEN) if form.get(f"k_{i}") == "1"]
    keys = []
    for i in range(int(form.get("s_count") or 0)):
        s = {"bezeichnung": _s(form, f"s_bez_{i}"), "nummer": _s(form, f"s_nr_{i}"),
             "ausgabe": _iso(form, f"s_aus_{i}"), "rueckgabe": _iso(form, f"s_rueck_{i}"), "bemerkung": _s(form, f"s_bem_{i}")}
        if any(s.values()):
            keys.append(s)
    f["schluessel"] = keys


@app.get("/fahrer/neu")
def fahrer_new_form(request: Request):
    return render(request, "fahrer.html", f=store.new_fahrer(), neu=True, its=[], termine=[], fahrzeuge=[], error="")


@app.post("/fahrer/neu")
async def fahrer_new(request: Request):
    form = await request.form()
    f = store.new_fahrer()
    _fahrer_from_form(f, form)
    if not (f["name"] or f["vorname"]):
        return render(request, "fahrer.html", f=f, neu=True, its=[], termine=[], fahrzeuge=[], error="Bitte einen Namen eintragen.")
    store.update(lambda d: d["fahrer"].append(f))
    return back(f"/fahrer/{f['id']}", "Fahrer angelegt")


@app.get("/fahrer/{fid}")
def fahrer_view(request: Request, fid: str):
    data = store.load()
    try:
        f = store.find(data["fahrer"], fid)
    except KeyError:
        raise HTTPException(404, "Fahrer nicht gefunden")
    termine = sorted((t for t in data["termine"] if fid in t.get("teilnehmer", [])),
                     key=lambda t: t.get("datum") or "", reverse=True)
    return render(request, "fahrer.html", f=f, neu=False, error="", msg=request.query_params.get("msg", ""),
                  its=FA.items_for(f, data["termine"], data["einstellungen"], today()), termine=termine,
                  fahrzeuge=FA.vehicles_for(f, data["fahrzeuge"], data["termine"], today()),
                  fahrzeug_namen={v["id"]: v["bezeichnung"] for v in data["fahrzeuge"]})


@app.post("/fahrer/{fid}")
async def fahrer_save(request: Request, fid: str):
    form = await request.form()

    def fn(d):
        _fahrer_from_form(store.find(d["fahrer"], fid), form)
    try:
        store.update(fn)
    except KeyError:
        raise HTTPException(404)
    return back(f"/fahrer/{fid}", "Gespeichert")


@app.post("/fahrer/{fid}/erledigt")
async def fahrer_done(request: Request, fid: str):
    """Quick entry from the driver page: one Führerscheinkontrolle / Blaulichtunterweisung."""
    form = await request.form()
    art = _s(form, "art")
    if art not in store.ARTEN:
        raise HTTPException(400)
    datum = _iso(form, "datum")
    if not datum:
        return back(f"/fahrer/{fid}", "Bitte ein gültiges Datum eintragen")
    stored, errors = await _store_files(form)
    mangel = _s(form, "mangel")
    t = store.new_termin(art, datum=datum, unterweiser=_s(form, "durch"), teilnehmer=[fid],
                         maengel={fid: mangel} if mangel else {}, dateien=stored)
    store.update(lambda d: (store.find(d["fahrer"], fid), d["termine"].append(t)))
    return back(f"/fahrer/{fid}", " ".join(errors) or f"{store.ARTEN[art]} erfasst")


@app.post("/fahrer/{fid}/dokument")
async def fahrer_document(request: Request, fid: str):
    form = await request.form()
    stored, errors = await _store_files(form)
    label = _s(form, "bezeichnung") or "Dokument"

    def fn(d):
        store.find(d["fahrer"], fid).setdefault("dokumente", []).extend(
            {**s, "bezeichnung": label, "datum": today().isoformat()} for s in stored)
    store.update(fn)
    return back(f"/fahrer/{fid}", " ".join(errors) or "Dokument gespeichert")


@app.post("/fahrer/{fid}/dokument/{datei}/loeschen")
def fahrer_document_delete(fid: str, datei: str):
    def fn(d):
        f = store.find(d["fahrer"], fid)
        f["dokumente"] = [x for x in f.get("dokumente", []) if x["datei"] != datei]
    store.update(fn)
    images.delete(datei)
    return back(f"/fahrer/{fid}", "Dokument gelöscht")


@app.post("/fahrer/{fid}/loeschen")
async def fahrer_delete(request: Request, fid: str):
    form = await request.form()
    if form.get("sicher") != "1":
        return back(f"/fahrer/{fid}", "Zum Löschen bitte das Kästchen anhaken")

    def fn(d):
        f = store.find(d["fahrer"], fid)
        d["fahrer"].remove(f)
        for t in d["termine"]:
            if fid in t.get("teilnehmer", []):
                t["teilnehmer"].remove(fid)
            t.get("maengel", {}).pop(fid, None)
        return f
    f = store.update(fn)
    for doc in f.get("dokumente", []):
        images.delete(doc["datei"])
    return back("/fahrer", f"{store.full_name(f)} gelöscht")


# --- Termine (Kontrollen, Unterweisungen, Einweisungen) -----------------------------------------

@app.get("/termine")
def termine_list(request: Request, art: str = ""):
    data = store.load()
    termine = sorted((t for t in data["termine"] if not art or t["art"] == art),
                     key=lambda t: (t.get("datum") or "9999", t["created"]), reverse=True)
    return render(request, "termine.html", termine=termine, art=art, fahrzeuge=data["fahrzeuge"],
                  fahrzeug_namen={v["id"]: v["bezeichnung"] for v in data["fahrzeuge"]},
                  fahrer_map={f["id"]: f for f in data["fahrer"]},
                  msg=request.query_params.get("msg", ""), neu_art=request.query_params.get("neu", ""))


@app.post("/termine/neu")
async def termin_new(request: Request):
    form = await request.form()
    art = _s(form, "art")
    if art not in store.ARTEN:
        raise HTTPException(400)
    erkennen = form.get("erkennen") == "1" and bool(state.get("recognizer") and state["recognizer"].enabled)
    common = dict(datum=_iso(form, "datum"), unterweiser=_s(form, "unterweiser"), thema=_s(form, "thema"),
                  fahrzeuge=list(form.getlist("fahrzeuge")))
    if form.get("einzeln") == "1" and len(_files(form)) > 1:
        # a stack of single-person forms (one Einweisungsbogen per person): one Termin per file
        termine, errors = [], []
        for f in _files(form):
            try:
                pages = images.store_upload(await f.read(), f.filename)
            except images.BadFile as e:
                errors.append(str(e))
                continue
            t = store.new_termin(art, dateien=pages, **common)
            if erkennen:
                t["erkennung"] = {"status": "wartet"}
            termine.append(t)
        store.update(lambda d: d["termine"].extend(termine))
        _wake()
        note = f"{len(termine)} Protokolle angelegt" + (" – die Namen werden nacheinander gelesen, danach unter „prüfen“ durchgehen." if erkennen else ".")
        return back("/termine", " ".join([note] + errors))
    stored, errors = await _store_files(form)
    t = store.new_termin(art, dateien=stored, **common)
    if stored and erkennen:
        t["erkennung"] = {"status": "wartet"}
    store.update(lambda d: d["termine"].append(t))
    _wake()
    return back(f"/termin/{t['id']}", " ".join(errors))


def _pending(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Recognised Termine nobody has checked yet, oldest first."""
    return sorted((t for t in data["termine"] if (t.get("erkennung") or {}).get("status") == "fertig"
                   and not t["erkennung"].get("uebernommen")), key=lambda t: t["created"])


def _kennzeichen(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _vehicle_match(ergebnis: dict[str, Any], fahrzeuge: list[dict[str, Any]]) -> str | None:
    kz = _kennzeichen(ergebnis.get("kennzeichen", ""))
    for v in fahrzeuge:
        if kz and kz == _kennzeichen(v.get("kennzeichen", "")):
            return v["id"]
    name = match.norm(ergebnis.get("fahrzeug", ""))
    if name:  # "Transit GW-W" on the form = "GW-W" in the list (whole words)
        hits = [v["id"] for v in fahrzeuge if match.norm(v["bezeichnung"])
                and f" {match.norm(v['bezeichnung'])} " in f" {name} "]
        if len(hits) == 1:
            return hits[0]
    best = max(((match._ratio(name, match.norm(v["bezeichnung"])), v["id"]) for v in fahrzeuge), default=(0, None))
    return best[1] if name and best[0] >= 0.8 else None


def _wake() -> None:
    if "worker" in state:
        state["worker"].wake.set()


@app.get("/termin/{tid}")
def termin_view(request: Request, tid: str):
    data = store.load()
    try:
        t = store.find(data["termine"], tid)
    except KeyError:
        raise HTTPException(404, "Termin nicht gefunden")
    er = t.get("erkennung") or {}
    vorschlag, vorschlag_ids = [], set()
    if er.get("status") == "fertig":
        vorschlag = match.suggestions(er.get("ergebnis", {}).get("personen", []), data["fahrer"])
        for row in vorschlag:
            row["fehlende_klassen"] = []
            if row["fahrer_id"]:
                f = store.find(data["fahrer"], row["fahrer_id"])
                have = {e["klasse"] for e in f.get("klassen", [])}
                row["fehlende_klassen"] = [k for k in K.split(row["klassen"]) if k not in have]
                if row.get("unterschrieben", "").lower() != "nein":
                    vorschlag_ids.add(row["fahrer_id"])
            sr = K.parse_date(row.get("sonderrechte"))
            row["sonderrechte_datum"] = sr.isoformat() if sr else ""
            row["sonderrechte_schon"] = bool(sr and row["fahrer_id"] and any(
                x["art"] == "blaulicht" and x.get("datum") == sr.isoformat() and row["fahrer_id"] in x["teilnehmer"]
                for x in data["termine"]))
    pending = er.get("status") == "fertig" and not er.get("uebernommen")
    ergebnis = er.get("ergebnis") or {}
    fz_vorschlag = _vehicle_match(ergebnis, data["fahrzeuge"]) if er.get("status") == "fertig" else None
    art_vorschlag = "fahrzeug" if pending and (fz_vorschlag or ergebnis.get("kennzeichen")) and not t["fahrzeuge"] else t["art"]
    queue = [x["id"] for x in _pending(data) if x["id"] != tid]
    fahrer = sorted((f for f in data["fahrer"] if f.get("aktiv", True) or f["id"] in t["teilnehmer"]),
                    key=lambda f: store.full_name(f).casefold())
    fmap = {f["id"]: f for f in data["fahrer"]}
    eingewiesen = sorted((fmap[i] for i in t["teilnehmer"] if i in fmap), key=lambda f: store.full_name(f).casefold())
    return render(request, "termin.html", t=t, fahrer=fahrer, eingewiesen=eingewiesen, fahrzeuge=data["fahrzeuge"], er=er,
                  vorschlag=vorschlag, vorschlag_ids=vorschlag_ids if pending else set(), pending=pending,
                  ergebnis=ergebnis, datum_vorschlag=_suggested_date(t, er, pending), fz_vorschlag=fz_vorschlag,
                  art_vorschlag=art_vorschlag, queue=queue, msg=request.query_params.get("msg", ""),
                  erkennung_an=bool(state.get("recognizer") and state["recognizer"].enabled))


def _suggested_date(t: dict[str, Any], er: dict[str, Any], pending: bool) -> str:
    d = K.parse_date((er.get("ergebnis") or {}).get("datum")) if pending and not t.get("datum") else None
    return d.isoformat() if d else ""


@app.post("/termin/{tid}")
async def termin_save(request: Request, tid: str):
    form = await request.form()
    art = _s(form, "art")

    def fn(d):
        t = store.find(d["termine"], tid)
        if art in store.ARTEN:
            t["art"] = art
        t["datum"] = _iso(form, "datum")
        t["unterweiser"], t["thema"] = _s(form, "unterweiser"), _s(form, "thema")
        t["fahrzeuge"] = list(form.getlist("fahrzeuge")) if t["art"] == "fahrzeug" else []
        known = {f["id"] for f in d["fahrer"]}
        t["teilnehmer"] = [i for i in form.getlist("teilnehmer") if i in known]
        t["maengel"] = {i: _s(form, f"mangel_{i}") for i in t["teilnehmer"] if _s(form, f"mangel_{i}")} if t["art"] == "fs" else {}
        if (t.get("erkennung") or {}).get("status") == "fertig":
            t["erkennung"]["uebernommen"] = True
            # classes read from the protocol, confirmed per row
            rows = t["erkennung"].get("ergebnis", {}).get("personen", [])
            for i, row in enumerate(rows):
                fid = _s(form, f"klassen_{i}")
                if fid in known:
                    f = store.find(d["fahrer"], fid)
                    have = {e["klasse"] for e in f["klassen"]}
                    neu = [k for k in K.split(row.get("klassen", "")) if k not in have]
                    f["klassen"] += [{"klasse": k, "gueltig_bis": ""} for k in neu]
                    _taken_over(t, fid, neu)
                # "letzte Schulung §35 + §38" on an Einweisungsbogen -> its own Blaulichtunterweisung
                fid = _s(form, f"sonderrechte_{i}")
                sr = K.parse_date(row.get("sonderrechte"))
                if fid in known and sr and not any(x["art"] == "blaulicht" and x.get("datum") == sr.isoformat()
                                                   and fid in x["teilnehmer"] for x in d["termine"]):
                    d["termine"].append(store.new_termin("blaulicht", datum=sr.isoformat(), teilnehmer=[fid],
                                                         thema="laut Einweisungsprotokoll (Schulung §35/§38)",
                                                         quelle=tid))
        return t
    try:
        t = store.update(fn)
    except KeyError:
        raise HTTPException(404)
    note = "Gespeichert" if t["datum"] else "Gespeichert – ohne Datum zählt der Termin noch nicht"
    if form.get("weiter") == "1":
        nxt = [x for x in _pending(store.load()) if x["id"] != tid]
        return back(f"/termin/{nxt[0]['id']}" if nxt else "/termine", note + (f" – noch {len(nxt)} zu prüfen" if nxt else " – alle geprüft"))
    return back(f"/termin/{tid}", note)


@app.post("/termin/{tid}/fahrzeug-anlegen")
def termin_new_vehicle(tid: str):
    """Create the vehicle read on an Einweisungsbogen and assign the Termin to it."""
    def fn(d):
        t = store.find(d["termine"], tid)
        e = (t.get("erkennung") or {}).get("ergebnis") or {}
        v = {"id": store.new_id(), "bezeichnung": e.get("fahrzeug") or e.get("kennzeichen") or "Fahrzeug",
             "kennzeichen": e.get("kennzeichen", ""), "klasse": "", "aktiv": True}
        d["fahrzeuge"].append(v)
        t["art"], t["fahrzeuge"] = "fahrzeug", [v["id"]]
        return v
    try:
        v = store.update(fn)
    except KeyError:
        raise HTTPException(404)
    return back(f"/termin/{tid}", f"Fahrzeug „{v['bezeichnung']}“ angelegt – benötigte Klasse unter Fahrzeuge eintragen")


@app.post("/termin/{tid}/dateien")
async def termin_add_files(request: Request, tid: str):
    form = await request.form()
    stored, errors = await _store_files(form)
    store.update(lambda d: store.find(d["termine"], tid)["dateien"].extend(stored))
    return back(f"/termin/{tid}", " ".join(errors) or f"{len(stored)} Seite(n) hinzugefügt")


@app.post("/termin/{tid}/datei/{datei}/drehen")
async def termin_rotate(request: Request, tid: str, datei: str):
    form = await request.form()
    try:
        images.rotate(datei, int(form.get("grad") or 90))
    except KeyError:
        raise HTTPException(404)
    return back(f"/termin/{tid}")


@app.post("/termin/{tid}/datei/{datei}/loeschen")
def termin_file_delete(tid: str, datei: str):
    def fn(d):
        t = store.find(d["termine"], tid)
        t["dateien"] = [x for x in t["dateien"] if x["datei"] != datei]
    store.update(fn)
    images.delete(datei)
    return back(f"/termin/{tid}", "Seite entfernt")


@app.post("/termin/{tid}/erkennen")
def termin_recognize(tid: str):
    def fn(d):
        t = store.find(d["termine"], tid)
        t["erkennung"] = {"status": "wartet"}
    store.update(fn)
    _wake()
    return back(f"/termin/{tid}", "Namenserkennung gestartet")


@app.post("/termin/{tid}/neuer-fahrer")
async def termin_new_driver(request: Request, tid: str):
    """Create a driver from a recognised row (with the classes read) and tick them."""
    form = await request.form()
    idx = int(form.get("index") or -1)

    def fn(d):
        t = store.find(d["termine"], tid)
        rows = (t.get("erkennung") or {}).get("ergebnis", {}).get("personen", [])
        if not 0 <= idx < len(rows):
            raise KeyError(idx)
        row = rows[idx]
        bis = K.parse_date(row.get("gueltig_bis"), zukunft=True)
        kl = [{"klasse": k, "gueltig_bis": bis.isoformat() if bis and k in K.BEFRISTET else ""} for k in K.split(row.get("klassen", ""))]
        geb = K.parse_date(row.get("geburtsdatum"))
        f = store.new_fahrer(name=row.get("name", ""), vorname=row.get("vorname", ""), klassen=kl,
                             geburtsdatum=geb.isoformat() if geb else "", registernummer=row.get("registernummer", ""),
                             quelle=tid)
        d["fahrer"].append(f)
        _taken_over(t, f["id"], [k["klasse"] for k in kl])
        t["teilnehmer"].append(f["id"])
        return f
    try:
        f = store.update(fn)
    except KeyError:
        raise HTTPException(404)
    return back(f"/termin/{tid}", f"{store.full_name(f)} angelegt und angehakt")


@app.post("/termin/{tid}/loeschen")
async def termin_delete(request: Request, tid: str):
    form = await request.form()
    if form.get("sicher") != "1":
        return back(f"/termin/{tid}", "Zum Löschen bitte das Kästchen anhaken")

    try:
        gone, undone = store.update(lambda d: _delete_termine(d, {store.find(d["termine"], tid)["id"]}))
    except KeyError:
        raise HTTPException(404)
    _delete_files(gone)
    return back("/termine", "Termin gelöscht" + undone)


@app.post("/termine/loeschen")
async def termine_delete(request: Request):
    """Delete several Termine at once (list page), with their photos."""
    form = await request.form()
    ids = set(form.getlist("auswahl"))
    if not ids:
        return back("/termine", "Nichts ausgewählt")
    if form.get("sicher") != "1":
        return back("/termine", "Zum Löschen bitte „wirklich löschen“ anhaken")

    gone, undone = store.update(lambda d: _delete_termine(d, ids))
    _delete_files(gone)
    return back("/termine", f"{len(gone)} Termin(e) gelöscht" + undone)


def _taken_over(t: dict[str, Any], fid: str, klassen: list[str]) -> None:
    """Remember which classes a Termin added to a driver, so deleting the Termin takes them back."""
    if klassen:
        have = t.setdefault("uebernommen", {}).setdefault(fid, [])
        have += [k for k in klassen if k not in have]


def _delete_termine(d: dict[str, Any], ids: set[str]) -> tuple[list[dict[str, Any]], str]:
    """Delete Termine and undo what they put into the drivers: the classes taken over from the
    protocol, the Blaulichtunterweisung derived from it, and drivers created from it that nothing
    else refers to (no other Termin, no keys, no documents). Returns the deleted Termine and a note."""
    chosen = set(ids)
    ids = chosen | {t["id"] for t in d["termine"] if t.get("quelle") in chosen}  # derived Blaulichtunterweisungen
    gone = [t for t in d["termine"] if t["id"] in ids]
    d["termine"] = [t for t in d["termine"] if t["id"] not in ids]
    used = {fid for t in d["termine"] for fid in t.get("teilnehmer", [])}
    removed = [f for f in d["fahrer"] if f.get("quelle") in ids and f["id"] not in used
               and not f.get("schluessel") and not f.get("dokumente")]
    d["fahrer"] = [f for f in d["fahrer"] if f not in removed]
    still = {(fid, k) for t in d["termine"] for fid, ks in (t.get("uebernommen") or {}).items() for k in ks}
    fahrer = {f["id"]: f for f in d["fahrer"]}
    klassen = 0
    for t in gone:
        for fid, ks in (t.get("uebernommen") or {}).items():
            f = fahrer.get(fid)
            if not f:
                continue
            drop = {k for k in ks if (fid, k) not in still}
            klassen += sum(1 for e in f["klassen"] if e["klasse"] in drop)
            f["klassen"] = [e for e in f["klassen"] if e["klasse"] not in drop]
    abgeleitet = sum(1 for t in gone if t["id"] not in chosen)
    parts = []
    if klassen:
        parts.append(f"{klassen} übernommene Klasse(n) entfernt")
    if abgeleitet:
        parts.append(f"{abgeleitet} daraus abgeleitete Blaulichtunterweisung(en) gelöscht")
    if removed:
        parts.append(f"{len(removed)} daraus angelegte(r) Fahrer gelöscht ({', '.join(store.full_name(f) for f in removed)})")
    return gone, (" – " + ", ".join(parts)) if parts else ""


def _delete_files(termine: list[dict[str, Any]]) -> None:
    for t in termine:
        for x in t.get("dateien", []):
            images.delete(x["datei"])


@app.post("/fahrerliste/loeschen")
async def fahrer_delete_many(request: Request):
    form = await request.form()
    ids = set(form.getlist("auswahl"))
    if not ids:
        return back("/fahrer", "Nichts ausgewählt")
    if form.get("sicher") != "1":
        return back("/fahrer", "Zum Löschen bitte „wirklich löschen“ anhaken")

    def fn(d):
        gone = [f for f in d["fahrer"] if f["id"] in ids]
        d["fahrer"] = [f for f in d["fahrer"] if f["id"] not in ids]
        for t in d["termine"]:
            t["teilnehmer"] = [i for i in t.get("teilnehmer", []) if i not in ids]
            for i in ids:
                t.get("maengel", {}).pop(i, None)
        return gone
    gone = store.update(fn)
    for f in gone:
        for doc in f.get("dokumente", []):
            images.delete(doc["datei"])
    return back("/fahrer", f"{len(gone)} Fahrer gelöscht")


@app.get("/nachweis/{datei}")
def nachweis(datei: str):
    try:
        p = images.path(datei)
    except KeyError:
        raise HTTPException(404)
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


# --- vehicles ----------------------------------------------------------------------------------

@app.get("/fahrzeuge")
def fahrzeuge_view(request: Request):
    data = store.load()
    fahrer = sorted((f for f in data["fahrer"] if f.get("aktiv", True)), key=lambda f: store.full_name(f).casefold())
    matrix = [(f, FA.vehicles_for(f, data["fahrzeuge"], data["termine"], today())) for f in fahrer]
    return render(request, "fahrzeuge.html", fahrzeuge=data["fahrzeuge"], matrix=matrix,
                  aktive=[v for v in data["fahrzeuge"] if v.get("aktiv", True)], msg=request.query_params.get("msg", ""))


@app.post("/fahrzeuge")
async def fahrzeuge_save(request: Request):
    form = await request.form()

    def fn(d):
        weg = {v["id"] for v in d["fahrzeuge"] if form.get(f"loeschen_{v['id']}") == "1"}
        d["fahrzeuge"] = [v for v in d["fahrzeuge"] if v["id"] not in weg]
        for t in d["termine"]:
            t["fahrzeuge"] = [x for x in t.get("fahrzeuge", []) if x not in weg]
        for v in d["fahrzeuge"]:
            vid = v["id"]
            v["bezeichnung"] = _s(form, f"bez_{vid}") or v["bezeichnung"]
            v["kennzeichen"] = _s(form, f"kz_{vid}")
            v["klasse"] = K.normalize(_s(form, f"kl_{vid}"))
            v["aktiv"] = form.get(f"aktiv_{vid}") == "1"
        if _s(form, "bez_neu"):
            d["fahrzeuge"].append({"id": store.new_id(), "bezeichnung": _s(form, "bez_neu"), "kennzeichen": _s(form, "kz_neu"),
                                   "klasse": K.normalize(_s(form, "kl_neu")), "aktiv": True})
    store.update(fn)
    return back("/fahrzeuge", "Gespeichert")


# --- settings, export, print, help -------------------------------------------------------------

@app.get("/einstellungen")
def settings_view(request: Request):
    return render(request, "einstellungen.html", e=store.load()["einstellungen"], msg=request.query_params.get("msg", ""),
                  data_dir=str(C.DATA_DIR))


@app.post("/einstellungen")
async def settings_save(request: Request):
    form = await request.form()

    def num(key: str, default: int, lo: int, hi: int) -> int:
        try:
            return max(lo, min(hi, int(_s(form, key))))
        except ValueError:
            return default

    def fn(d):
        e = d["einstellungen"]
        e["fs_monate"] = num("fs_monate", 6, 1, 36)
        e["blaulicht_monate"] = num("blaulicht_monate", 12, 1, 36)
        e["vorwarnung_tage"] = num("vorwarnung_tage", 30, 0, 365)
        e["modus"] = "kalender" if form.get("modus") == "kalender" else "abstand"
        e["organisation"] = _s(form, "organisation")
    store.update(fn)
    return back("/einstellungen", "Gespeichert")


@app.get("/export.xlsx")
def export_xlsx():
    body = export.build(store.load(), today())
    name = f"Fahrerkartei {today().isoformat()}.xlsx"
    return Response(body, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(name)}"})


@app.get("/druck")
def print_view(request: Request):
    data = store.load()
    return render(request, "druck.html", rows=_fahrer_rows(data, "aktiv"), items=FA.all_items(data, today()),
                  fahrer={f["id"]: f for f in data["fahrer"]}, e=data["einstellungen"])


@app.get("/hilfe")
def help_view(request: Request):
    return render(request, "hilfe.html", e=store.load()["einstellungen"])
